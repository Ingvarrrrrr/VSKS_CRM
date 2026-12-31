import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import { join, extname } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = fileURLToPath(new URL('.', import.meta.url))
const DIST = join(__dirname, 'dist')
const API = 'http://127.0.0.1:8000'
const PORT = 3080

const MIME = {
  '.html': 'text/html',
  '.js': 'application/javascript',
  '.css': 'text/css',
  '.json': 'application/json',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.eot': 'application/vnd.ms-fontobject',
  '.glb': 'model/gltf-binary',
  '.wasm': 'application/wasm',
}

createServer(async (req, res) => {
  // Proxy /api to backend
  if (req.url.startsWith('/api')) {
    try {
      const url = API + req.url
      const headers = { ...req.headers, host: '127.0.0.1:8000' }
      const proxyRes = await fetch(url, {
        method: req.method,
        headers,
        body: ['POST', 'PUT', 'PATCH'].includes(req.method) ? req : undefined,
        duplex: 'half',
      })
      res.writeHead(proxyRes.status, Object.fromEntries(proxyRes.headers))
      const buf = Buffer.from(await proxyRes.arrayBuffer())
      res.end(buf)
    } catch (e) {
      res.writeHead(502)
      res.end('Bad Gateway')
    }
    return
  }

  // Static files
  const pathOnly = req.url.split('?')[0]
  let filePath = join(DIST, pathOnly === '/' ? 'index.html' : pathOnly)

  function getCacheControl(p) {
    if (p.startsWith('/assets/')) {
      return 'public, max-age=31536000, immutable'
    }
    if (
      p === '/' ||
      p === '/index.html' ||
      p === '/sw.js' ||
      p === '/custom-sw.js' ||
      p === '/manifest.webmanifest' ||
      p.includes('workbox')
    ) {
      return 'no-cache, no-store, must-revalidate'
    }
    return 'no-cache'
  }

  try {
    const data = await readFile(filePath)
    const ext = extname(filePath)
    res.writeHead(200, {
      'Content-Type': MIME[ext] || 'application/octet-stream',
      'Cache-Control': getCacheControl(pathOnly),
    })
    res.end(data)
  } catch {
    // Инцидент на проде 20.09.2026 22:43: во время поочерёдной замены двух
    // фронт-контейнеров браузер владельца запросил у СТАРОГО контейнера новый
    // /assets/index-<hash>.css, тот файла не имел и отдал index.html с кодом 200
    // (этот SPA-фолбэк). Внешний nginx добавил Cache-Control: immutable на год —
    // браузер закэшировал HTML как CSS, и страница осталась без стилей до
    // очистки данных сайта. Ассеты и любые файлы с расширением при отсутствии
    // обязаны отвечать 404 без кэша — фолбэк на index.html только для маршрутов SPA.
    if (pathOnly.startsWith('/assets/') || extname(pathOnly)) {
      res.writeHead(404, { 'Content-Type': 'text/plain', 'Cache-Control': 'no-store' })
      res.end('Not Found')
      return
    }
    // SPA fallback
    const index = await readFile(join(DIST, 'index.html'))
    res.writeHead(200, {
      'Content-Type': 'text/html',
      'Cache-Control': 'no-cache, no-store, must-revalidate',
    })
    res.end(index)
  }
}).listen(PORT, '0.0.0.0', () => {
  console.log(`CRM server running on http://0.0.0.0:${PORT}`)
})
