import { onBeforeUnmount, ref, watch, type Ref } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { DRACOLoader } from 'three/examples/jsm/loaders/DRACOLoader.js'
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js'
import { buildShowroomEnvironment, type ShowroomEnvHandle } from './garageShowroomEnv'
import { applyVehiclePaint, cacheOriginalMaterials, type PaintFinish } from './garagePaint'
import type { GarageDefect } from './useVehicleGarage'

export type CameraPreset = 'front34' | 'rear34' | 'side' | 'top' | 'reset'

export interface ProjectedPin {
  id: number
  x: number
  y: number
  visible: boolean
  backfacing: boolean
}

export interface PlacedDefectCoords {
  pos_x: number
  pos_y: number
  pos_z: number
  normal_x: number | null
  normal_y: number | null
  normal_z: number | null
}

interface UseGarageThreeSceneOptions {
  containerRef: Ref<HTMLElement | null>
  canvasRef: Ref<HTMLCanvasElement | null>
  defects: Ref<GarageDefect[]>
  isPlacingDefect: Ref<boolean>
  inspectorOpen?: Ref<boolean>
  onPlaceDefect: (coords: PlacedDefectCoords) => void
}

function disposeObject3D(root: THREE.Object3D) {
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

export function useGarageThreeScene(options: UseGarageThreeSceneOptions) {
  const loadingModel = ref(false)
  const modelError = ref<string | null>(null)
  const projectedPins = ref<ProjectedPin[]>([])

  let renderer: THREE.WebGLRenderer | null = null
  let scene: THREE.Scene | null = null
  let camera: THREE.PerspectiveCamera | null = null
  let controls: OrbitControls | null = null
  let envRT: THREE.WebGLRenderTarget | null = null
  let keyLight: THREE.DirectionalLight | null = null
  let showroomEnv: ShowroomEnvHandle | null = null
  let modelGroup: THREE.Group | null = null
  let currentModelRoot: THREE.Object3D | null = null
  let resizeObserver: ResizeObserver | null = null
  let rafId = 0
  let loadSeq = 0
  let modelRadius = 2.6
  let modelCenterY = 0.85

  let currentPaintColor: string | null = null
  let currentPaintFinish: PaintFinish = 'gloss'

  const raycaster = new THREE.Raycaster()
  const pointerDownPos = { x: 0, y: 0 }
  const dracoLoader = new DRACOLoader()
  dracoLoader.setDecoderPath('/draco/')
  const loader = new GLTFLoader()
  loader.setDRACOLoader(dracoLoader)

  let animState: {
    active: boolean
    startTime: number
    duration: number
    fromPos: THREE.Vector3
    toPos: THREE.Vector3
    fromTarget: THREE.Vector3
    toTarget: THREE.Vector3
  } | null = null

  function _initScene() {
    const container = options.containerRef.value
    const canvas = options.canvasRef.value
    if (!container || !canvas || renderer) return

    const width = Math.max(container.clientWidth, 320)
    const height = Math.max(container.clientHeight, 240)

    renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true,
      powerPreference: 'high-performance',
    })
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
    renderer.setSize(width, height, false)
    renderer.toneMapping = THREE.ACESFilmicToneMapping
    renderer.toneMappingExposure = 1.15
    renderer.shadowMap.enabled = true
    renderer.shadowMap.type = THREE.PCFSoftShadowMap
    renderer.outputColorSpace = THREE.SRGBColorSpace

    scene = new THREE.Scene()
    scene.background = new THREE.Color(0xe6ecf3)
    scene.fog = new THREE.Fog(0xe6ecf3, 28, 65)

    const pmrem = new THREE.PMREMGenerator(renderer)
    const roomEnv = new RoomEnvironment()
    envRT = pmrem.fromScene(roomEnv, 0.04)
    scene.environment = envRT.texture
    roomEnv.dispose()
    pmrem.dispose()

    camera = new THREE.PerspectiveCamera(40, width / height, 0.1, 120)
    camera.position.set(-2.6, 1.75, 5.6)

    controls = new OrbitControls(camera, canvas)
    controls.enableDamping = true
    controls.dampingFactor = 0.075
    controls.enablePan = true
    controls.maxPolarAngle = Math.PI * 0.488
    controls.minPolarAngle = 0.08
    controls.minDistance = 1.6
    controls.maxDistance = 15
    controls.target.set(-0.6, 0.75, 0)

    // Настоящий 3D-лофт-шоурум Forza Motorsport 3
    showroomEnv = buildShowroomEnvironment(scene)

    // Локальный ключевой свет для максимально чёткой контактной тени под машиной
    keyLight = new THREE.DirectionalLight(0xfffcf5, 1.15)
    keyLight.position.set(7.5, 9.5, 5.2)
    keyLight.castShadow = true
    keyLight.shadow.mapSize.set(2048, 2048)
    keyLight.shadow.bias = -0.00035
    keyLight.shadow.camera.near = 1
    keyLight.shadow.camera.far = 36
    _updateShadowFrustum(4.5)
    scene.add(keyLight)

    modelGroup = new THREE.Group()
    scene.add(modelGroup)

    canvas.addEventListener('pointerdown', _onPointerDown)
    canvas.addEventListener('pointerup', _onPointerUp)

    resizeObserver = new ResizeObserver(() => _handleResize())
    resizeObserver.observe(container)

    _animate()
  }

  function _updateShadowFrustum(extent: number) {
    if (!keyLight) return
    const cam = keyLight.shadow.camera
    cam.left = -extent
    cam.right = extent
    cam.top = extent
    cam.bottom = -extent
    cam.updateProjectionMatrix()
  }

  function _handleResize() {
    const container = options.containerRef.value
    if (!container || !renderer || !camera) return
    const w = Math.max(container.clientWidth, 320)
    const h = Math.max(container.clientHeight, 240)
    camera.aspect = w / h
    camera.updateProjectionMatrix()
    renderer.setSize(w, h, false)
  }

  function _animateCameraTo(toPos: THREE.Vector3, toTarget: THREE.Vector3, duration = 460) {
    if (!camera || !controls) return
    animState = {
      active: true,
      startTime: performance.now(),
      duration,
      fromPos: camera.position.clone(),
      toPos: toPos.clone(),
      fromTarget: controls.target.clone(),
      toTarget: toTarget.clone(),
    }
  }

  function fitCameraToModel(preset: CameraPreset = 'front34', animate = true) {
    if (!camera || !controls) return
    const isDrawerOpen = Boolean(options.inspectorOpen?.value)
    const target = new THREE.Vector3(0, modelCenterY, 0)
    const fovRad = (camera.fov * Math.PI) / 180
    const distFactor = isDrawerOpen ? 1.22 : 0.92
    const dist = Math.min(Math.max((modelRadius / Math.sin(fovRad / 2)) * distFactor, 3.3), 13.6)

    let dir = new THREE.Vector3(-0.46, 0.13, 0.88)
    if (preset === 'rear34') dir = new THREE.Vector3(0.68, 0.22, -0.70)
    else if (preset === 'side') dir = new THREE.Vector3(-0.73, 0.12, 0.67)
    else if (preset === 'top') dir = new THREE.Vector3(0.0, 1.0, 0.22)

    dir.normalize()

    // В главном ракурсе (front34): в «Осмотр 360°» сдвигаем авто в правую свободную зону (от левого меню),
    // а при открытой правой шторке центрируем машину строго в проёме между левым меню и правой панелью.
    if (preset === 'front34') {
      const forwardFlat = new THREE.Vector3(-dir.x, 0, -dir.z).normalize()
      const rightVec = new THREE.Vector3().crossVectors(forwardFlat, new THREE.Vector3(0, 1, 0)).normalize()
      const shiftFactor = isDrawerOpen ? 0.02 : -0.42
      target.addScaledVector(rightVec, modelRadius * shiftFactor)
    }

    const pos = target.clone().addScaledVector(dir, dist)
    // Не выходим за пределы стен шоурума
    pos.x = THREE.MathUtils.clamp(pos.x, -11.4, 11.4)
    pos.z = THREE.MathUtils.clamp(pos.z, -8.4, 13.8)
    pos.y = THREE.MathUtils.clamp(pos.y, 0.5, 7.2)

    if (animate) {
      _animateCameraTo(pos, target)
    } else {
      animState = null
      camera.position.copy(pos)
      controls.target.copy(target)
      controls.update()
    }
  }

  function setCameraPreset(preset: CameraPreset) {
    fitCameraToModel(preset === 'reset' ? 'front34' : preset, true)
  }

  function setPaint(hexColor: string | null, finish: PaintFinish) {
    currentPaintColor = hexColor
    currentPaintFinish = finish
    if (currentModelRoot) {
      applyVehiclePaint(currentModelRoot, hexColor, finish)
    }
  }

  function focusOnPoint(x: number, y: number, z: number) {
    if (!camera || !controls) return
    const target = new THREE.Vector3(x, y, z)
    const outward = new THREE.Vector3(x, Math.max(y - modelCenterY * 0.4, 0.35), z)
    if (outward.lengthSq() < 0.05) outward.set(-0.5, 0.4, 0.8)
    outward.normalize()
    const dist = Math.max(modelRadius * 0.9, 1.85)
    const pos = target.clone().addScaledVector(outward, dist)
    pos.y = Math.max(pos.y, 0.45)
    _animateCameraTo(pos, target, 480)
  }

  async function loadModel(url: string) {
    _initScene()
    if (!scene || !modelGroup) return

    const seq = ++loadSeq
    loadingModel.value = true
    modelError.value = null

    try {
      const gltf = await loader.loadAsync(url)
      if (seq !== loadSeq) {
        disposeObject3D(gltf.scene)
        return
      }

      if (currentModelRoot) {
        modelGroup.remove(currentModelRoot)
        disposeObject3D(currentModelRoot)
        currentModelRoot = null
      }

      const root = gltf.scene
      root.traverse((child) => {
        if ((child as THREE.Mesh).isMesh) {
          child.castShadow = true
          child.receiveShadow = true
        }
      })

      cacheOriginalMaterials(root)
      applyVehiclePaint(root, currentPaintColor, currentPaintFinish)

      const rawBox = new THREE.Box3().setFromObject(root)
      const center = rawBox.getCenter(new THREE.Vector3())
      const size = rawBox.getSize(new THREE.Vector3())

      // Центрируем X/Z и сажаем колёсами строго на пол y = 0
      root.position.x -= center.x
      root.position.z -= center.z
      root.position.y -= rawBox.min.y

      // Разворот корпуса носом вправо-вперёд (Front 3/4 как в Forza Motorsport 3)
      modelGroup.rotation.y = -0.82
      modelGroup.add(root)
      currentModelRoot = root

      const centeredBox = new THREE.Box3().setFromObject(modelGroup)
      const sphere = centeredBox.getBoundingSphere(new THREE.Sphere())
      modelRadius = Math.max(sphere.radius, 1.4)
      modelCenterY = Math.max(size.y * 0.42, 0.55)

      _updateShadowFrustum(Math.max(modelRadius * 1.45, 4.0))

      if (controls) {
        controls.minDistance = Math.max(modelRadius * 0.58, 1.3)
        controls.maxDistance = Math.min(Math.max(modelRadius * 3.8, 11), 13.5)
      }

      fitCameraToModel('front34', false)
    } catch (e: any) {
      if (seq === loadSeq) {
        modelError.value = e?.message || 'Не удалось загрузить 3D-модель'
      }
    } finally {
      if (seq === loadSeq) {
        loadingModel.value = false
      }
    }
  }

  function _onPointerDown(ev: PointerEvent) {
    pointerDownPos.x = ev.clientX
    pointerDownPos.y = ev.clientY
  }

  function _onPointerUp(ev: PointerEvent) {
    if (!options.isPlacingDefect.value || !camera || !modelGroup || !options.canvasRef.value) return
    const dx = ev.clientX - pointerDownPos.x
    const dy = ev.clientY - pointerDownPos.y
    if (Math.hypot(dx, dy) > 5) return

    const rect = options.canvasRef.value.getBoundingClientRect()
    const ndc = new THREE.Vector2(
      ((ev.clientX - rect.left) / rect.width) * 2 - 1,
      -((ev.clientY - rect.top) / rect.height) * 2 + 1,
    )
    raycaster.setFromCamera(ndc, camera)
    const hits = raycaster.intersectObjects(modelGroup.children, true)
    if (!hits.length) return

    const hit = hits[0]
    const localPoint = modelGroup.worldToLocal(hit.point.clone())
    let nx: number | null = null
    let ny: number | null = null
    let nz: number | null = null
    if (hit.face) {
      const worldNormal = hit.face.normal
        .clone()
        .transformDirection(hit.object.matrixWorld)
        .normalize()
      nx = Number(worldNormal.x.toFixed(4))
      ny = Number(worldNormal.y.toFixed(4))
      nz = Number(worldNormal.z.toFixed(4))
    }

    options.onPlaceDefect({
      pos_x: Number(localPoint.x.toFixed(4)),
      pos_y: Number(localPoint.y.toFixed(4)),
      pos_z: Number(localPoint.z.toFixed(4)),
      normal_x: nx,
      normal_y: ny,
      normal_z: nz,
    })
  }

  function _projectPins() {
    if (!camera || !options.canvasRef.value) return
    const width = options.canvasRef.value.clientWidth
    const height = options.canvasRef.value.clientHeight
    if (!width || !height) return

    const camPos = camera.position
    const next: ProjectedPin[] = []
    for (const d of options.defects.value) {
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
    projectedPins.value = next
  }

  function _animate() {
    rafId = requestAnimationFrame(_animate)
    if (animState && animState.active && camera && controls) {
      const t = Math.min((performance.now() - animState.startTime) / animState.duration, 1)
      const eased = 1 - Math.pow(1 - t, 3)
      camera.position.lerpVectors(animState.fromPos, animState.toPos, eased)
      controls.target.lerpVectors(animState.fromTarget, animState.toTarget, eased)
      if (t >= 1) animState.active = false
    }
    controls?.update()
    if (renderer && scene && camera) {
      renderer.render(scene, camera)
      _projectPins()
    }
  }

  function dispose() {
    cancelAnimationFrame(rafId)
    resizeObserver?.disconnect()
    resizeObserver = null

    const canvas = options.canvasRef.value
    if (canvas) {
      canvas.removeEventListener('pointerdown', _onPointerDown)
      canvas.removeEventListener('pointerup', _onPointerUp)
    }

    if (currentModelRoot) {
      disposeObject3D(currentModelRoot)
      currentModelRoot = null
    }
    showroomEnv?.dispose()
    showroomEnv = null
    if (scene) disposeObject3D(scene)
    envRT?.dispose()
    controls?.dispose()
    dracoLoader.dispose()
    renderer?.dispose()

    renderer = null
    scene = null
    camera = null
    controls = null
    envRT = null
    modelGroup = null
    keyLight = null
  }

  if (options.inspectorOpen) {
    watch(options.inspectorOpen, () => {
      if (currentModelRoot) fitCameraToModel('front34', true)
    })
  }

  onBeforeUnmount(dispose)

  return {
    loadingModel,
    modelError,
    projectedPins,
    loadModel,
    setCameraPreset,
    setPaint,
    focusOnPoint,
    dispose,
  }
}
