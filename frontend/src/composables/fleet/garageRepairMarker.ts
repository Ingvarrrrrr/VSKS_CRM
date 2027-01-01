import * as THREE from 'three'

export interface RepairStepFocusTarget {
  focus_point: [number, number, number]
  camera_offset?: [number, number, number] | null
  part_label?: string
  hide_body?: boolean
}

export interface RepairMarkerHandle {
  group: THREE.Group
  setPosition: (localPoint: THREE.Vector3) => void
  hide: () => void
  update: (nowMs: number, camera: THREE.Camera | null) => void
  dispose: () => void
}

export function computeLocalFocusPoint(
  localBox: THREE.Box3,
  focusPoint: [number, number, number],
): THREE.Vector3 {
  const [nx, ny, nz] = focusPoint
  const x = localBox.min.x + (localBox.max.x - localBox.min.x) * nx
  const y = localBox.min.y + (localBox.max.y - localBox.min.y) * ny
  const z = localBox.min.z + (localBox.max.z - localBox.min.z) * nz
  return new THREE.Vector3(x, y, z)
}

export function computeRepairStepCameraPos(
  worldTarget: THREE.Vector3,
  cameraOffset: [number, number, number] | null | undefined,
  modelRotationY: number,
  modelRadius: number,
  modelCenterY: number,
): THREE.Vector3 {
  let pos: THREE.Vector3
  if (cameraOffset && cameraOffset.length === 3) {
    const offset = new THREE.Vector3(cameraOffset[0], cameraOffset[1], cameraOffset[2])
    if (offset.lengthSq() >= 0.01) {
      offset.applyAxisAngle(new THREE.Vector3(0, 1, 0), modelRotationY)
      pos = worldTarget.clone().add(offset)
    } else {
      pos = worldTarget.clone().add(new THREE.Vector3(-0.6, 0.7, 1.3))
    }
  } else {
    const outward = new THREE.Vector3(
      worldTarget.x,
      Math.max(worldTarget.y - modelCenterY * 0.4, 0.35),
      worldTarget.z,
    )
    if (outward.lengthSq() < 0.05) outward.set(-0.5, 0.45, 0.8)
    outward.normalize()
    const dist = Math.max(modelRadius * 0.85, 1.75)
    pos = worldTarget.clone().addScaledVector(outward, dist)
  }
  pos.x = THREE.MathUtils.clamp(pos.x, -11.4, 11.4)
  pos.z = THREE.MathUtils.clamp(pos.z, -8.4, 13.8)
  pos.y = THREE.MathUtils.clamp(pos.y, 0.38, 7.2)
  return pos
}

export function disposeThreeObject(root: THREE.Object3D): void {
  root.traverse((obj) => {
    const mesh = obj as THREE.Mesh
    if (mesh.geometry) mesh.geometry.dispose()
    const mats = Array.isArray(mesh.material) ? mesh.material : mesh.material ? [mesh.material] : []
    for (const mat of mats) {
      for (const value of Object.values(mat as unknown as Record<string, unknown>)) {
        if (value && typeof value === 'object' && 'isTexture' in value) {
          (value as THREE.Texture).dispose()
        }
      }
      mat.dispose()
    }
  })
}

export function createRepairMarkerHandle(): RepairMarkerHandle {
  const group = new THREE.Group()
  group.visible = false
  group.renderOrder = 999

  const coreGeo = new THREE.SphereGeometry(0.056, 24, 24)
  const coreMat = new THREE.MeshBasicMaterial({
    color: 0xff4518,
    transparent: true,
    opacity: 0.96,
    depthTest: false,
    depthWrite: false,
  })
  const coreMesh = new THREE.Mesh(coreGeo, coreMat)
  coreMesh.renderOrder = 1000
  group.add(coreMesh)

  const haloGeo = new THREE.SphereGeometry(0.092, 20, 20)
  const haloMat = new THREE.MeshBasicMaterial({
    color: 0xff7a1a,
    transparent: true,
    opacity: 0.28,
    depthTest: false,
    depthWrite: false,
  })
  const haloMesh = new THREE.Mesh(haloGeo, haloMat)
  haloMesh.renderOrder = 999
  group.add(haloMesh)

  const ringGeo = new THREE.RingGeometry(0.085, 0.128, 36)
  const ring1Mat = new THREE.MeshBasicMaterial({
    color: 0xff5722,
    side: THREE.DoubleSide,
    transparent: true,
    opacity: 0.9,
    depthTest: false,
    depthWrite: false,
  })
  const ring1 = new THREE.Mesh(ringGeo, ring1Mat)
  ring1.renderOrder = 999
  group.add(ring1)

  const ring2Mat = new THREE.MeshBasicMaterial({
    color: 0xfb923c,
    side: THREE.DoubleSide,
    transparent: true,
    opacity: 0.7,
    depthTest: false,
    depthWrite: false,
  })
  const ring2 = new THREE.Mesh(ringGeo, ring2Mat)
  ring2.renderOrder = 998
  group.add(ring2)

  function setPosition(localPoint: THREE.Vector3) {
    group.position.copy(localPoint)
    group.visible = true
  }

  function hide() {
    group.visible = false
  }

  function update(nowMs: number, camera: THREE.Camera | null) {
    if (!group.visible) return
    const sec = nowMs * 0.001
    const coreScale = 1 + 0.18 * Math.sin(sec * 5.2)
    coreMesh.scale.setScalar(coreScale)
    haloMesh.scale.setScalar(1 + 0.26 * Math.sin(sec * 3.8 + 0.6))

    if (camera) {
      ring1.lookAt(camera.position)
      ring2.lookAt(camera.position)
    }

    const p1 = (sec * 0.78) % 1
    ring1.scale.setScalar(1 + p1 * 1.75)
    ring1Mat.opacity = (1 - p1) * 0.88

    const p2 = (sec * 0.78 + 0.5) % 1
    ring2.scale.setScalar(1 + p2 * 1.75)
    ring2Mat.opacity = (1 - p2) * 0.72
  }

  function dispose() {
    coreGeo.dispose()
    coreMat.dispose()
    haloGeo.dispose()
    haloMat.dispose()
    ringGeo.dispose()
    ring1Mat.dispose()
    ring2Mat.dispose()
  }

  return { group, setPosition, hide, update, dispose }
}

export interface PinProjectable {
  id: number
  pos_x: number
  pos_y: number
  pos_z: number
  normal_x: number | null
  normal_y: number | null
  normal_z: number | null
}

export interface ProjectedPinItem {
  id: number
  x: number
  y: number
  visible: boolean
  backfacing: boolean
}

export function projectDefectsToScreen(
  defects: PinProjectable[],
  camera: THREE.Camera,
  modelGroup: THREE.Object3D | null,
  width: number,
  height: number,
): ProjectedPinItem[] {
  const camPos = camera.position
  const next: ProjectedPinItem[] = []
  for (const d of defects) {
    const worldPos = new THREE.Vector3(d.pos_x, d.pos_y, d.pos_z)
    if (modelGroup) modelGroup.localToWorld(worldPos)

    let backfacing = false
    if (d.normal_x != null && d.normal_y != null && d.normal_z != null) {
      const toCam = camPos.clone().sub(worldPos).normalize()
      const norm = new THREE.Vector3(d.normal_x, d.normal_y, d.normal_z).normalize()
      backfacing = norm.dot(toCam) < -0.18
    }

    const ndc = worldPos.project(camera)
    const visible = ndc.z >= -1 && ndc.z <= 1
    next.push({
      id: d.id,
      x: (ndc.x * 0.5 + 0.5) * width,
      y: (-ndc.y * 0.5 + 0.5) * height,
      visible,
      backfacing,
    })
  }
  return next
}

export function computeCameraPresetPose(
  preset: 'front34' | 'rear34' | 'side' | 'top' | 'reset',
  fovDeg: number,
  modelRadius: number,
  modelCenterY: number,
  isDrawerOpen: boolean,
): { pos: THREE.Vector3; target: THREE.Vector3 } {
  const target = new THREE.Vector3(0, modelCenterY, 0)
  const fovRad = (fovDeg * Math.PI) / 180
  const distFactor = isDrawerOpen ? 1.22 : 0.92
  const dist = Math.min(Math.max((modelRadius / Math.sin(fovRad / 2)) * distFactor, 3.3), 13.6)

  let dir = new THREE.Vector3(-0.46, 0.13, 0.88)
  if (preset === 'rear34') dir = new THREE.Vector3(0.68, 0.22, -0.70)
  else if (preset === 'side') dir = new THREE.Vector3(-0.73, 0.12, 0.67)
  else if (preset === 'top') dir = new THREE.Vector3(0.0, 1.0, 0.22)
  dir.normalize()

  if (preset === 'front34' || preset === 'reset') {
    const forwardFlat = new THREE.Vector3(-dir.x, 0, -dir.z).normalize()
    const rightVec = new THREE.Vector3().crossVectors(forwardFlat, new THREE.Vector3(0, 1, 0)).normalize()
    target.addScaledVector(rightVec, modelRadius * (isDrawerOpen ? 0.02 : -0.42))
  }

  const pos = target.clone().addScaledVector(dir, dist)
  pos.x = THREE.MathUtils.clamp(pos.x, -11.4, 11.4)
  pos.z = THREE.MathUtils.clamp(pos.z, -8.4, 13.8)
  pos.y = THREE.MathUtils.clamp(pos.y, 0.5, 7.2)
  return { pos, target }
}
