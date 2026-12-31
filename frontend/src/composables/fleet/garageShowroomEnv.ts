import * as THREE from 'three'
import { Reflector } from 'three/examples/jsm/objects/Reflector.js'

export interface ShowroomEnvHandle {
  group: THREE.Group
  sunLight: THREE.DirectionalLight
  dispose: () => void
}

function createConcreteFloorTexture(): THREE.CanvasTexture {
  const size = 1024
  const canvas = document.createElement('canvas')
  canvas.width = size
  canvas.height = size
  const ctx = canvas.getContext('2d')!

  ctx.fillStyle = '#e3e8ee'
  ctx.fillRect(0, 0, size, size)

  // Мягкая неоднородность шлифованного бетона
  for (let i = 0; i < 4800; i += 1) {
    const x = Math.random() * size
    const y = Math.random() * size
    const r = 1 + Math.random() * 5
    const v = 216 + Math.floor(Math.random() * 24)
    ctx.fillStyle = `rgba(${v}, ${v + 3}, ${v + 7}, 0.09)`
    ctx.beginPath()
    ctx.arc(x, y, r, 0, Math.PI * 2)
    ctx.fill()
  }

  // Тонкие швы бетонных плит (сетка 4×4)
  ctx.strokeStyle = 'rgba(148, 163, 184, 0.34)'
  ctx.lineWidth = 2
  const step = size / 4
  for (let i = 0; i <= 4; i += 1) {
    const p = Math.round(i * step) + 0.5
    ctx.beginPath()
    ctx.moveTo(p, 0)
    ctx.lineTo(p, size)
    ctx.stroke()
    ctx.beginPath()
    ctx.moveTo(0, p)
    ctx.lineTo(size, p)
    ctx.stroke()
  }

  const tex = new THREE.CanvasTexture(canvas)
  tex.wrapS = THREE.RepeatWrapping
  tex.wrapT = THREE.RepeatWrapping
  tex.repeat.set(5, 4)
  tex.colorSpace = THREE.SRGBColorSpace
  tex.anisotropy = 4
  return tex
}

function createSkyBackdropTexture(): THREE.CanvasTexture {
  const canvas = document.createElement('canvas')
  canvas.width = 512
  canvas.height = 512
  const ctx = canvas.getContext('2d')!
  const grad = ctx.createLinearGradient(0, 0, 0, 512)
  grad.addColorStop(0, '#eaf2ff')
  grad.addColorStop(0.55, '#f6f9ff')
  grad.addColorStop(0.82, '#e4ebf5')
  grad.addColorStop(1, '#d3dce6')
  ctx.fillStyle = grad
  ctx.fillRect(0, 0, 512, 512)

  // Мягкий силуэт уличного здания за окном как в Forza Motorsport 3
  ctx.fillStyle = 'rgba(218, 226, 236, 0.65)'
  ctx.fillRect(30, 320, 180, 192)
  ctx.fillRect(280, 290, 210, 222)

  const tex = new THREE.CanvasTexture(canvas)
  tex.colorSpace = THREE.SRGBColorSpace
  return tex
}

function addBox(
  parent: THREE.Group,
  w: number,
  h: number,
  d: number,
  x: number,
  y: number,
  z: number,
  mat: THREE.Material,
  castShadow = false,
  receiveShadow = true,
): THREE.Mesh {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat)
  mesh.position.set(x, y, z)
  mesh.castShadow = castShadow
  mesh.receiveShadow = receiveShadow
  parent.add(mesh)
  return mesh
}

function buildRightWindowWall(
  group: THREE.Group,
  concreteMat: THREE.Material,
  steelMat: THREE.Material,
  skyMat: THREE.Material,
) {
  const wallX = 12.6
  // Небо за панорамными окнами
  const skyPlane = new THREE.Mesh(new THREE.PlaneGeometry(24, 10.5), skyMat)
  skyPlane.position.set(wallX + 2.2, 4.8, 0)
  skyPlane.rotation.y = -Math.PI / 2
  group.add(skyPlane)

  // Цоколь и верхний пояс правой стены
  addBox(group, 0.45, 0.45, 22, wallX, 0.225, 0, concreteMat, false, true)
  addBox(group, 0.45, 1.1, 22, wallX, 8.95, 0, concreteMat, false, true)

  // 4 бетонные колонны, между ними 3 панорамных проёма (z: -9..9)
  const colZs = [-9.2, -3.2, 2.8, 8.8]
  for (const cz of colZs) {
    addBox(group, 0.65, 9.2, 0.72, wallX - 0.05, 4.6, cz, concreteMat, true, true)
  }

  // Стальные оконные переплёты (отбрасывают полосатые тени на пол шоурума)
  const bays = [
    [-8.84, -3.56],
    [-2.84, 2.44],
    [3.16, 8.44],
  ]
  for (const [zStart, zEnd] of bays) {
    const span = zEnd - zStart
    const centerZ = (zStart + zEnd) / 2
    // Горизонтальные импосты
    for (const yPos of [0.48, 2.35, 4.45, 6.55, 8.38]) {
      addBox(group, 0.14, 0.09, span, wallX, yPos, centerZ, steelMat, true, false)
    }
    // Вертикальные импосты (4 секции на окно)
    const cols = 4
    for (let i = 0; i <= cols; i += 1) {
      const zPos = zStart + (span * i) / cols
      addBox(group, 0.14, 7.9, 0.08, wallX, 4.43, zPos, steelMat, true, false)
    }
  }
}

function buildBackWallAndMezzanine(
  group: THREE.Group,
  concreteMat: THREE.Material,
  darkWallMat: THREE.Material,
  steelMat: THREE.Material,
) {
  const wallZ = -9.6
  // Нижняя правая часть стены и центральная колонна
  addBox(group, 14.2, 3.75, 0.4, 5.5, 1.875, wallZ, concreteMat, false, true)
  addBox(group, 0.85, 3.75, 0.55, -1.3, 1.875, wallZ + 0.08, concreteMat, true, true)

  // Гаражные ворота слева-сзади (как на референсе)
  addBox(group, 4.8, 3.75, 0.4, -10.1, 1.875, wallZ, concreteMat, false, true)
  // Заглублённая тёмная ниша бокса
  addBox(group, 6.1, 3.4, 0.25, -4.7, 1.7, wallZ - 0.65, darkWallMat, false, true)
  addBox(group, 0.25, 3.4, 0.75, -7.75, 1.7, wallZ - 0.3, darkWallMat, false, true)
  addBox(group, 0.25, 3.4, 0.75, -1.65, 1.7, wallZ - 0.3, darkWallMat, false, true)

  // Ребристые секционные ворота наверху проёма
  const shutterMat = new THREE.MeshStandardMaterial({
    color: 0x56606c,
    roughness: 0.55,
    metalness: 0.35,
  })
  for (let i = 0; i < 6; i += 1) {
    addBox(group, 5.95, 0.2, 0.08, -4.7, 2.25 + i * 0.22, wallZ - 0.15, shutterMat, true, true)
  }

  // Горизонтальная балка между нижним ярусом и антресолью
  addBox(group, 25.6, 0.36, 0.52, 0, 3.78, wallZ + 0.05, concreteMat, true, true)

  // Верхний ярус: матовое антресольное остекление с мягким свечением
  const mezzanineGlassMat = new THREE.MeshStandardMaterial({
    color: 0xcbd7e6,
    emissive: 0xdfe9f5,
    emissiveIntensity: 0.32,
    roughness: 0.48,
    metalness: 0.14,
  })
  addBox(group, 24.4, 2.75, 0.1, 0, 5.3, wallZ - 0.05, mezzanineGlassMat, false, false)

  // Стальные переплёты антресоли
  for (const yPos of [3.98, 5.3, 6.62]) {
    addBox(group, 24.4, 0.09, 0.18, 0, yPos, wallZ + 0.02, steelMat, false, false)
  }
  for (let xPos = -11.5; xPos <= 11.5; xPos += 2.3) {
    addBox(group, 0.09, 2.75, 0.18, xPos, 5.3, wallZ + 0.02, steelMat, false, false)
  }

  // Верхняя перемычка стены над антресолью
  addBox(group, 25.6, 1.4, 0.45, 0, 7.35, wallZ, concreteMat, false, true)
}

function buildRoofAndTrusses(group: THREE.Group, steelMat: THREE.Material) {
  // Светлый потолок с яркими потолочными световыми окнами (skylights)
  const ceilingMat = new THREE.MeshStandardMaterial({
    color: 0xdbe2ea,
    roughness: 0.78,
    metalness: 0.08,
  })
  const skylightMat = new THREE.MeshBasicMaterial({ color: 0xf9fcff })

  addBox(group, 26, 0.25, 22, 0, 8.05, 0, ceilingMat, false, false)
  for (const xPos of [-3.5, 4.2]) {
    const sky = new THREE.Mesh(new THREE.PlaneGeometry(5.2, 16), skylightMat)
    sky.rotation.x = Math.PI / 2
    sky.position.set(xPos, 7.88, 0)
    group.add(sky)
  }

  // Стальные поперечные фермы потолка (как на референсе)
  const trussMat = new THREE.MeshStandardMaterial({
    color: 0x64748b,
    roughness: 0.45,
    metalness: 0.55,
  })
  for (const zPos of [-6.8, -2.2, 2.4, 7.0]) {
    // Нижний пояс фермы
    addBox(group, 25.2, 0.14, 0.14, 0, 6.75, zPos, trussMat, false, false)
    // Верхний пояс
    addBox(group, 25.2, 0.14, 0.14, 0, 7.68, zPos, trussMat, false, false)
    // Вертикальные и наклонные раскосы
    for (let xPos = -10; xPos <= 10; xPos += 2.5) {
      addBox(group, 0.08, 0.92, 0.08, xPos, 7.22, zPos, steelMat, false, false)
      const diag = new THREE.Mesh(new THREE.BoxGeometry(0.07, 1.35, 0.07), steelMat)
      diag.position.set(xPos + 1.25, 7.22, zPos)
      diag.rotation.z = (xPos / 2.5) % 2 === 0 ? 0.85 : -0.85
      group.add(diag)
    }
  }

  // Подвесные линейные LED-светильники
  const ledBodyMat = new THREE.MeshStandardMaterial({ color: 0x94a3b8, metalness: 0.6, roughness: 0.35 })
  const ledGlowMat = new THREE.MeshBasicMaterial({ color: 0xffffff })
  for (const zPos of [-4.5, 0.2, 4.8]) {
    addBox(group, 3.8, 0.06, 0.16, 0.6, 6.45, zPos, ledBodyMat, false, false)
    const glow = new THREE.Mesh(new THREE.PlaneGeometry(3.6, 0.12), ledGlowMat)
    glow.rotation.x = Math.PI / 2
    glow.position.set(0.6, 6.415, zPos)
    group.add(glow)
  }
}

export function buildShowroomEnvironment(scene: THREE.Scene): ShowroomEnvHandle {
  const group = new THREE.Group()
  const disposables: Array<{ dispose: () => void }> = []

  const concreteTex = createConcreteFloorTexture()
  const skyTex = createSkyBackdropTexture()
  disposables.push(concreteTex, skyTex)

  // 1. Зеркальное отражение пола через Reflector + полупрозрачный полированный бетон + ShadowMaterial
  const reflectorGeo = new THREE.PlaneGeometry(26, 26)
  const reflector = new Reflector(reflectorGeo, {
    clipBias: 0.003,
    textureWidth: 1024,
    textureHeight: 1024,
    color: 0xcbd5e1,
  })
  reflector.rotation.x = -Math.PI / 2
  reflector.position.set(0, -0.004, 2)
  group.add(reflector)
  disposables.push(reflectorGeo, reflector)

  const floorMat = new THREE.MeshStandardMaterial({
    map: concreteTex,
    color: 0xf1f5f9,
    transparent: true,
    opacity: 0.72,
    roughness: 0.26,
    metalness: 0.08,
  })
  const floorGeo = new THREE.PlaneGeometry(26, 26)
  const floorMesh = new THREE.Mesh(floorGeo, floorMat)
  floorMesh.rotation.x = -Math.PI / 2
  floorMesh.position.set(0, 0, 2)
  floorMesh.receiveShadow = true
  group.add(floorMesh)

  const shadowMat = new THREE.ShadowMaterial({ color: 0x0f172a, opacity: 0.24 })
  const shadowFloor = new THREE.Mesh(new THREE.PlaneGeometry(26, 26), shadowMat)
  shadowFloor.rotation.x = -Math.PI / 2
  shadowFloor.position.set(0, 0.002, 2)
  shadowFloor.receiveShadow = true
  group.add(shadowFloor)

  // 2. Архитектура стен и потолка
  const concreteMat = new THREE.MeshStandardMaterial({
    color: 0xcad3de,
    roughness: 0.86,
    metalness: 0.04,
  })
  const leftWallMat = new THREE.MeshStandardMaterial({
    color: 0xe8edf3,
    roughness: 0.9,
    metalness: 0.02,
  })
  const darkWallMat = new THREE.MeshStandardMaterial({
    color: 0x3b434d,
    roughness: 0.82,
    metalness: 0.1,
  })
  const steelMat = new THREE.MeshStandardMaterial({
    color: 0x334155,
    roughness: 0.44,
    metalness: 0.55,
  })
  const skyMat = new THREE.MeshBasicMaterial({ map: skyTex })

  // Левая спокойная стена под левый HUD
  addBox(group, 0.45, 9.6, 26, -12.6, 4.8, 2, leftWallMat, false, true)
  // Небольшой угловой выступ левой стены-перегородки (как в Forza Motorsport 3 слева)
  addBox(group, 4.4, 9.6, 0.45, -10.4, 4.8, -5.8, leftWallMat, false, true)
  // Замыкающая стена позади камеры (для отражений в стёклах и кузове)
  addBox(group, 26, 9.6, 0.45, 0, 4.8, 15.2, leftWallMat, false, false)

  buildRightWindowWall(group, concreteMat, steelMat, skyMat)
  buildBackWallAndMezzanine(group, concreteMat, darkWallMat, steelMat)
  buildRoofAndTrusses(group, steelMat)

  // 3. Солнечный направленный свет сквозь панорамные окна справа (рисует полосы на полу)
  const sunLight = new THREE.DirectionalLight(0xfffaf0, 2.35)
  sunLight.position.set(17.5, 8.2, 2.2)
  sunLight.castShadow = true
  sunLight.shadow.mapSize.set(2048, 2048)
  sunLight.shadow.bias = -0.0004
  sunLight.shadow.camera.near = 2
  sunLight.shadow.camera.far = 42
  sunLight.shadow.camera.left = -13
  sunLight.shadow.camera.right = 13
  sunLight.shadow.camera.top = 12
  sunLight.shadow.camera.bottom = -12
  group.add(sunLight)

  // Мягкое заполнение шоурума
  group.add(new THREE.HemisphereLight(0xf8fbff, 0xd8e0ea, 1.18))

  const fillLight = new THREE.DirectionalLight(0xe0ecff, 0.85)
  fillLight.position.set(-9, 6.5, 6)
  group.add(fillLight)

  const frontLight = new THREE.DirectionalLight(0xffffff, 0.72)
  frontLight.position.set(2.5, 2.6, 10)
  group.add(frontLight)

  const backRim = new THREE.DirectionalLight(0xf1f6ff, 0.78)
  backRim.position.set(-3, 7, -8)
  group.add(backRim)

  scene.add(group)

  return {
    group,
    sunLight,
    dispose: () => {
      for (const item of disposables) {
        item.dispose()
      }
      group.traverse((obj) => {
        const mesh = obj as THREE.Mesh
        if (mesh.geometry) mesh.geometry.dispose()
        const mats = Array.isArray(mesh.material)
          ? mesh.material
          : mesh.material
            ? [mesh.material]
            : []
        for (const m of mats) {
          m.dispose()
        }
      })
    },
  }
}
