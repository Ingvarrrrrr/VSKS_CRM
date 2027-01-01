import * as THREE from 'three'

export type PaintFinish = 'gloss' | 'metallic' | 'matte'

interface OrigMaterialSnapshot {
  color: THREE.Color
  roughness: number
  metalness: number
  envMapIntensity: number
  map: THREE.Texture | null
  clearcoat: number
  clearcoatRoughness: number
}

const NON_BODY_KEYWORDS = [
  'glass',
  'window',
  'windshield',
  'windscreen',
  'tire',
  'tyre',
  'wheel',
  'rubber',
  'rim',
  'alloy',
  'hub',
  'brake',
  'caliper',
  'disc',
  'chrome',
  'exhaust',
  'muffler',
  'light',
  'lamp',
  'headlight',
  'taillight',
  'beacon',
  'signal',
  'blink',
  'mirror',
  'interior',
  'seat',
  'dash',
  'steering',
  'cabin',
  'plate',
  'number',
  'grill',
  'grille',
  'radiator',
  'wiper',
  'antenna',
  'logo',
  'badge',
  'emblem',
  'chassis',
  'frame',
  'axle',
  'susp',
  'undercarriage',
  'black',
  'dark',
  'plastic',
  'trim',
  'mud',
  'step',
  'ladder',
  'tent',
  'canvas',
  'awning',
  'cargo',
  'wood',
]

const BODY_KEYWORDS = [
  'body',
  'paint',
  'car_paint',
  'carpaint',
  'exterior',
  'hood',
  'bonnet',
  'door',
  'fender',
  'roof',
  'trunk',
  'bumper',
  'hull',
  'cab',
]

function hasKeyword(text: string, words: string[]): boolean {
  const low = text.toLowerCase()
  return words.some(w => low.includes(w))
}

function getLuminance(color: THREE.Color): number {
  return 0.2126 * color.r + 0.7152 * color.g + 0.0722 * color.b
}

function isBodyMaterial(mat: THREE.MeshStandardMaterial, meshName: string): boolean {
  const matName = mat.name || ''
  const combined = `${meshName} ${matName}`

  if (mat.transparent && mat.opacity < 0.85) return false
  if (hasKeyword(combined, NON_BODY_KEYWORDS)) return false

  const explicitlyBody = hasKeyword(combined, BODY_KEYWORDS)
  if (explicitlyBody) return true

  const lum = getLuminance(mat.color)
  // Отсекаем тёмную резину, днище и неокрашенный матовый пластик
  if (lum < 0.075 && mat.roughness > 0.72) return false
  // Отсекаем чистый яркий хром
  if (mat.metalness > 0.88 && mat.roughness < 0.16 && lum > 0.52) return false

  return true
}

export function cacheOriginalMaterials(root: THREE.Object3D): number {
  const uniqueMats = new Set<THREE.Material>()
  let hasExplicitBodyMat = false

  root.traverse((obj) => {
    const mesh = obj as THREE.Mesh
    if (!mesh.isMesh) return
    const mats = Array.isArray(mesh.material) ? mesh.material : mesh.material ? [mesh.material] : []
    for (const mat of mats) {
      if (!(mat instanceof THREE.MeshStandardMaterial)) continue
      const combined = `${mesh.name || ''} ${mat.name || ''}`
      if (!hasKeyword(combined, NON_BODY_KEYWORDS) && hasKeyword(combined, BODY_KEYWORDS)) {
        hasExplicitBodyMat = true
      }
    }
  })

  root.traverse((obj) => {
    const mesh = obj as THREE.Mesh
    if (!mesh.isMesh) return
    const mats = Array.isArray(mesh.material) ? mesh.material : mesh.material ? [mesh.material] : []
    for (const mat of mats) {
      uniqueMats.add(mat)
      if (!(mat instanceof THREE.MeshStandardMaterial)) continue
      if (!mat.userData.__origPaint) {
        const phys = mat as THREE.MeshPhysicalMaterial
        const snap: OrigMaterialSnapshot = {
          color: mat.color.clone(),
          roughness: mat.roughness,
          metalness: mat.metalness,
          envMapIntensity: mat.envMapIntensity ?? 1,
          map: mat.map ?? null,
          clearcoat: typeof phys.clearcoat === 'number' ? phys.clearcoat : 0,
          clearcoatRoughness: typeof phys.clearcoatRoughness === 'number' ? phys.clearcoatRoughness : 0.15,
        }
        mat.userData.__origPaint = snap
        const combined = `${mesh.name || ''} ${mat.name || ''}`
        if (hasExplicitBodyMat) {
          mat.userData.__isBodyPaint =
            !hasKeyword(combined, NON_BODY_KEYWORDS) && hasKeyword(combined, BODY_KEYWORDS)
        } else {
          mat.userData.__isBodyPaint = isBodyMaterial(mat, mesh.name || '')
        }
      } else if (mat.userData.__isBodyPaint) {
        // Если материал переиспользуется на явном некузовном меше — не красим его
        if (hasKeyword(mesh.name || '', NON_BODY_KEYWORDS)) {
          mat.userData.__isBodyPaint = false
        }
      }
    }
  })

  root.userData.__uniqueMatCount = uniqueMats.size
  return uniqueMats.size
}

export function applyVehiclePaint(
  root: THREE.Object3D | null,
  hexColor: string | null,
  finish: PaintFinish = 'gloss',
): void {
  if (!root) return
  if (typeof root.userData.__uniqueMatCount !== 'number') {
    cacheOriginalMaterials(root)
  }

  const uniqueMatCount = Number(root.userData.__uniqueMatCount || 0)
  const visited = new Set<THREE.Material>()

  root.traverse((obj) => {
    const mesh = obj as THREE.Mesh
    if (!mesh.isMesh) return
    const mats = Array.isArray(mesh.material) ? mesh.material : mesh.material ? [mesh.material] : []
    for (const mat of mats) {
      if (visited.has(mat) || !(mat instanceof THREE.MeshStandardMaterial)) continue
      visited.add(mat)

      const orig = mat.userData.__origPaint as OrigMaterialSnapshot | undefined
      if (!orig) continue

      if (!hexColor) {
        mat.color.copy(orig.color)
        mat.roughness = orig.roughness
        mat.metalness = orig.metalness
        mat.envMapIntensity = orig.envMapIntensity
        mat.map = orig.map
        if ('clearcoat' in mat) {
          (mat as THREE.MeshPhysicalMaterial).clearcoat = orig.clearcoat
          ;(mat as THREE.MeshPhysicalMaterial).clearcoatRoughness = orig.clearcoatRoughness
        }
        mat.needsUpdate = true
        continue
      }

      if (!mat.userData.__isBodyPaint) continue

      mat.color.set(hexColor)
      // Если у модели >= 3 материалов (кузов отделён от стёкол/шин), отключаем цветной map,
      // чтобы перекраска была чистой и насыщенной без грязного умножения на исходную ливрею.
      mat.map = uniqueMatCount >= 3 ? null : orig.map

      const phys = mat as THREE.MeshPhysicalMaterial
      if (finish === 'metallic') {
        mat.metalness = 0.72
        mat.roughness = 0.24
        mat.envMapIntensity = 1.5
        if ('clearcoat' in phys) {
          phys.clearcoat = 0.65
          phys.clearcoatRoughness = 0.16
        }
      } else if (finish === 'matte') {
        mat.metalness = 0.12
        mat.roughness = 0.68
        mat.envMapIntensity = 0.6
        if ('clearcoat' in phys) {
          phys.clearcoat = 0
          phys.clearcoatRoughness = 0.5
        }
      } else {
        mat.metalness = 0.25
        mat.roughness = 0.22
        mat.envMapIntensity = 1.3
        if ('clearcoat' in phys) {
          phys.clearcoat = 0.85
          phys.clearcoatRoughness = 0.12
        }
      }
      mat.needsUpdate = true
    }
  })
}

interface XrayMaterialSnapshot {
  transparent: boolean
  opacity: number
  depthWrite: boolean
}

const XRAY_KEEP_SOLID_KEYWORDS = [
  'tire',
  'tyre',
  'wheel',
  'rim',
  'alloy',
  'hub',
  'brake',
  'caliper',
  'disc',
  'chassis',
  'frame',
  'axle',
  'susp',
  'undercarriage',
  'radiator',
  'exhaust',
  'muffler',
]

export function setBodyXrayMode(root: THREE.Object3D | null, enabled: boolean): void {
  if (!root) return
  if (typeof root.userData.__uniqueMatCount !== 'number') {
    cacheOriginalMaterials(root)
  }

  let hasExplicitBodyFlag = false
  root.traverse((obj) => {
    const mesh = obj as THREE.Mesh
    if (!mesh.isMesh) return
    const mats = Array.isArray(mesh.material) ? mesh.material : mesh.material ? [mesh.material] : []
    for (const mat of mats) {
      if (mat?.userData?.__isBodyPaint) hasExplicitBodyFlag = true
    }
  })

  const visited = new Set<THREE.Material>()
  root.traverse((obj) => {
    const mesh = obj as THREE.Mesh
    if (!mesh.isMesh) return
    const mats = Array.isArray(mesh.material) ? mesh.material : mesh.material ? [mesh.material] : []
    for (const mat of mats) {
      if (!mat || visited.has(mat)) continue
      visited.add(mat)

      if (enabled) {
        if (!mat.userData.__origXray) {
          const snap: XrayMaterialSnapshot = {
            transparent: mat.transparent,
            opacity: mat.opacity,
            depthWrite: mat.depthWrite,
          }
          mat.userData.__origXray = snap
        }
        const combined = `${mesh.name || ''} ${mat.name || ''}`
        const isGlass = hasKeyword(combined, ['glass', 'window', 'windshield', 'windscreen'])
        const shouldFade = hasExplicitBodyFlag
          ? Boolean(mat.userData.__isBodyPaint) || isGlass
          : !hasKeyword(combined, XRAY_KEEP_SOLID_KEYWORDS)

        if (shouldFade) {
          mat.opacity = 0.22
          mat.transparent = true
          mat.depthWrite = false
          mat.needsUpdate = true
        }
      } else {
        const orig = mat.userData.__origXray as XrayMaterialSnapshot | undefined
        if (orig) {
          mat.transparent = orig.transparent
          mat.opacity = orig.opacity
          mat.depthWrite = orig.depthWrite
          mat.needsUpdate = true
          delete mat.userData.__origXray
        }
      }
    }
  })
}
