from __future__ import annotations

import csv
import html
import json
import mimetypes
import re
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from extract_stihl_catalog import extract_catalog, write_csv, write_review

ROOT = Path(__file__).resolve().parent
JOBS_DIR = ROOT / "app_exports"
HOST = "127.0.0.1"
PORT = 8765


INDEX_HTML = """<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Extractor de Catálogos</title>
  <link rel="stylesheet" href="/static/styles.css?v=premium3">
</head>
<body>
  <main class="shell">
    <section class="workspace">
      <header class="topbar">
        <div class="brand-lockup">
          <div class="brand-mark">EC</div>
          <div>
            <p class="eyebrow">Catálogo a WooCommerce</p>
            <h1>Extractor de datos</h1>
          </div>
        </div>
        <div class="status-pill" id="statusPill">Listo</div>
      </header>

      <div class="hero-grid">
        <div class="hero-copy">
          <p class="hero-kicker">PDF inteligente</p>
          <h2>Convierte tarifas complejas en un CSV listo para importar.</h2>
        </div>
        <div class="metrics">
          <div><span>14</span><small>Campos finales</small></div>
          <div><span>CSV</span><small>WooCommerce</small></div>
          <div><span>PDF</span><small>Origen</small></div>
        </div>
      </div>

      <div class="dropzone" id="dropzone">
        <input id="fileInput" type="file" accept=".pdf,application/pdf">
        <div class="upload-card">
          <div class="upload-icon">PDF</div>
          <div>
            <h2>Sube un catálogo</h2>
            <p id="fileName">Arrastra el PDF aquí o selecciónalo desde tu equipo.</p>
          </div>
        </div>
        <button class="button secondary" id="pickButton" type="button">Seleccionar PDF</button>
      </div>

      <div class="controls">
        <label class="field">
          <span>Existencias por defecto</span>
          <input id="stockInput" value="1" autocomplete="off">
        </label>
        <button class="button primary" id="extractButton" type="button" disabled>
          <span>Extraer CSV</span>
        </button>
      </div>

      <section class="result" id="result" hidden>
        <div>
          <p class="eyebrow">Resultado</p>
          <h2 id="resultTitle">Extracción completada</h2>
          <p id="resultText"></p>
        </div>
        <div class="downloads">
          <a class="button primary" id="csvLink" href="#">Descargar CSV</a>
          <a class="button secondary" id="reviewLink" href="#">Revisión</a>
        </div>
      </section>

      <section class="preview" id="preview" hidden>
        <div class="preview-head">
          <h2>Vista previa</h2>
          <span id="previewCount"></span>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>ID</th><th>SKU</th><th>Nombre</th><th>Precio normal</th><th>Descripción</th><th>Características</th><th>Categoría</th></tr>
            </thead>
            <tbody id="previewBody"></tbody>
          </table>
        </div>
      </section>
    </section>
  </main>
  <script src="/static/app.js?v=premium3"></script>
</body>
</html>
"""


STYLES_CSS = """
:root {
  color-scheme: light;
  --ink: #121316;
  --muted: #737782;
  --soft: #a2a8b4;
  --line: rgba(18, 19, 22, .1);
  --panel: rgba(255,255,255,.82);
  --panel-strong: rgba(255,255,255,.94);
  --accent: #0a84ff;
  --accent-dark: #0065d1;
  --accent-soft: rgba(10,132,255,.12);
  --ok: #147a49;
  --shadow: 0 30px 90px rgba(24, 34, 55, .16);
}

* { box-sizing: border-box; }

html { scroll-behavior: smooth; }

body {
  margin: 0;
  min-height: 100vh;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  color: var(--ink);
  background:
    linear-gradient(120deg, rgba(11, 58, 105, .08), transparent 34%),
    radial-gradient(circle at 16% 8%, rgba(10,132,255,.16), transparent 24rem),
    radial-gradient(circle at 86% 12%, rgba(255, 111, 97, .10), transparent 24rem),
    linear-gradient(180deg, #f7f9fc 0%, #edf1f6 48%, #f9fafc 100%);
}

body::before {
  content: "";
  position: fixed;
  inset: 0;
  pointer-events: none;
  background-image:
    linear-gradient(rgba(255,255,255,.46) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,.46) 1px, transparent 1px);
  background-size: 56px 56px;
  mask-image: linear-gradient(to bottom, rgba(0,0,0,.42), transparent 72%);
}

.shell {
  width: min(1180px, calc(100% - 32px));
  margin: 0 auto;
  padding: 42px 0 64px;
}

.workspace {
  position: relative;
  overflow: hidden;
  border: 1px solid rgba(255,255,255,.9);
  border-radius: 34px;
  background: var(--panel);
  box-shadow: var(--shadow);
  backdrop-filter: blur(28px) saturate(130%);
  padding: 30px;
}

.workspace::before {
  content: "";
  position: absolute;
  inset: 0;
  pointer-events: none;
  border-radius: inherit;
  background: linear-gradient(180deg, rgba(255,255,255,.72), transparent 26%);
}

.topbar, .controls, .result, .preview-head {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
}

.brand-lockup {
  display: flex;
  align-items: center;
  gap: 16px;
}

.brand-mark {
  display: grid;
  place-items: center;
  width: 52px;
  height: 52px;
  border: 1px solid rgba(255,255,255,.86);
  border-radius: 18px;
  background: linear-gradient(145deg, #101217, #343944);
  color: #fff;
  font-weight: 850;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.22), 0 14px 28px rgba(21,26,35,.2);
}

.eyebrow {
  margin: 0 0 6px;
  color: var(--muted);
  font-size: 12px;
  font-weight: 800;
  letter-spacing: .08em;
  text-transform: uppercase;
}

h1, h2 { margin: 0; letter-spacing: 0; }
h1 { font-size: clamp(34px, 5vw, 64px); line-height: .96; }
h2 { font-size: 22px; line-height: 1.15; }

.status-pill {
  min-width: 108px;
  text-align: center;
  padding: 10px 16px;
  border-radius: 999px;
  border: 1px solid rgba(20,122,73,.12);
  background: rgba(235,248,240,.9);
  color: var(--ok);
  font-weight: 800;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.78);
}

.hero-grid {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 22px;
  margin: 30px 0 22px;
  padding: 22px;
  border: 1px solid var(--line);
  border-radius: 24px;
  background:
    linear-gradient(135deg, rgba(18,19,22,.94), rgba(40,47,61,.9)),
    linear-gradient(90deg, rgba(10,132,255,.22), transparent);
  color: #fff;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.12), 0 18px 42px rgba(17,24,39,.18);
}

.hero-copy h2 {
  max-width: 620px;
  font-size: clamp(25px, 3.2vw, 42px);
  line-height: 1.05;
}

.hero-kicker {
  margin: 0 0 8px;
  color: rgba(255,255,255,.68);
  font-size: 13px;
  font-weight: 800;
  letter-spacing: .08em;
  text-transform: uppercase;
}

.metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(92px, 1fr));
  gap: 10px;
  min-width: 340px;
}

.metrics div {
  display: grid;
  align-content: center;
  min-height: 96px;
  padding: 16px;
  border: 1px solid rgba(255,255,255,.14);
  border-radius: 18px;
  background: rgba(255,255,255,.08);
}

.metrics span {
  display: block;
  font-size: 28px;
  font-weight: 850;
}

.metrics small {
  margin-top: 4px;
  color: rgba(255,255,255,.68);
  font-weight: 650;
}

.dropzone {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 22px;
  min-height: 188px;
  margin: 0 0 18px;
  padding: 26px;
  border: 1px dashed rgba(68,78,96,.34);
  border-radius: 26px;
  background:
    linear-gradient(180deg, rgba(255,255,255,.92), rgba(247,249,252,.84));
  box-shadow: inset 0 1px 0 #fff;
  transition: border-color .2s, transform .2s, background .2s, box-shadow .2s;
}

.dropzone.is-over {
  border-color: var(--accent);
  background: rgba(255,255,255,.98);
  transform: translateY(-1px);
  box-shadow: 0 18px 36px rgba(10,132,255,.12);
}

.dropzone.has-file {
  border-style: solid;
  border-color: rgba(20,122,73,.28);
  background: linear-gradient(180deg, rgba(250,255,252,.96), rgba(246,250,247,.9));
}

.status-pill.is-working {
  border-color: rgba(10,132,255,.18);
  background: rgba(232,243,255,.92);
  color: #075cac;
}

.status-pill.is-error {
  border-color: rgba(255,59,48,.18);
  background: rgba(255,239,238,.94);
  color: #b42318;
}

.dropzone input { position: absolute; inset: 0; opacity: 0; pointer-events: none; }

.upload-card {
  display: flex;
  align-items: center;
  gap: 22px;
  min-width: 0;
}

.upload-icon {
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  width: 86px;
  height: 106px;
  border-radius: 21px;
  background:
    linear-gradient(180deg, #ffffff, #eef2f8);
  border: 1px solid rgba(170,178,192,.45);
  color: #ff3b30;
  font-weight: 900;
  box-shadow: inset 0 1px 0 #fff, 0 18px 34px rgba(28,39,58,.12);
}

.dropzone h2 {
  font-size: 27px;
}

.dropzone p {
  margin: 8px 0 0;
  color: var(--muted);
  max-width: 620px;
  overflow-wrap: anywhere;
}

.controls {
  padding: 18px 20px;
  border: 1px solid var(--line);
  border-radius: 22px;
  background: var(--panel-strong);
  box-shadow: 0 12px 30px rgba(30,41,59,.06);
}

.field {
  display: grid;
  gap: 8px;
  min-width: 230px;
  color: var(--muted);
  font-size: 13px;
  font-weight: 750;
}

.field input {
  height: 46px;
  border: 1px solid rgba(31,41,55,.14);
  border-radius: 14px;
  padding: 0 16px;
  font: inherit;
  color: var(--ink);
  background: #fff;
  outline: none;
  box-shadow: inset 0 1px 2px rgba(15,23,42,.04);
}

.field input:focus {
  border-color: rgba(10,132,255,.55);
  box-shadow: 0 0 0 4px var(--accent-soft);
}

.button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-width: 132px;
  height: 46px;
  padding: 0 20px;
  border: 0;
  border-radius: 999px;
  font: inherit;
  font-weight: 850;
  text-decoration: none;
  cursor: pointer;
  transition: transform .18s, box-shadow .18s, background .18s;
}

.button:disabled {
  cursor: not-allowed;
  opacity: .48;
}

.button:hover:not(:disabled) { transform: translateY(-1px); }
.button:active:not(:disabled) { transform: translateY(0); }

.primary {
  background: linear-gradient(180deg, #1791ff, var(--accent));
  color: #fff;
  box-shadow: 0 12px 28px rgba(10,132,255,.28), inset 0 1px 0 rgba(255,255,255,.25);
}

.primary:hover:not(:disabled) {
  background: linear-gradient(180deg, #087df2, var(--accent-dark));
  box-shadow: 0 14px 30px rgba(10,132,255,.34), inset 0 1px 0 rgba(255,255,255,.2);
}

.secondary {
  background: rgba(238,241,246,.94);
  color: var(--ink);
  box-shadow: inset 0 1px 0 rgba(255,255,255,.9);
}

.secondary:hover {
  background: #e4e8ef;
}

.result, .preview {
  margin-top: 20px;
  border: 1px solid var(--line);
  border-radius: 22px;
  background: var(--panel-strong);
  padding: 22px;
  box-shadow: 0 14px 34px rgba(30,41,59,.07);
}

.result p:last-child {
  margin: 10px 0 0;
  color: var(--muted);
}

.downloads { display: flex; gap: 10px; flex-wrap: wrap; }

.table-wrap {
  overflow: auto;
  margin-top: 16px;
  border: 1px solid rgba(31,41,55,.1);
  border-radius: 18px;
  background: #fff;
}

table {
  width: 100%;
  border-collapse: collapse;
  background: #fff;
}

th, td {
  padding: 15px 16px;
  border-bottom: 1px solid #eef0f4;
  text-align: left;
  white-space: nowrap;
}

th {
  color: var(--muted);
  font-size: 12px;
  letter-spacing: .04em;
  text-transform: uppercase;
  background: #fbfcfe;
}

tbody tr:hover { background: #f8fbff; }
tbody tr:last-child td { border-bottom: 0; }
td:nth-child(3) { white-space: normal; min-width: 260px; }
td:nth-child(5) { white-space: normal; min-width: 300px; max-width: 420px; color: var(--muted); font-size: 13px; }
td:nth-child(6) { white-space: normal; min-width: 160px; font-size: 13px; }
#previewCount { color: var(--muted); font-weight: 750; }

@media (max-width: 720px) {
  .shell { width: min(100% - 20px, 1120px); padding: 20px 0; }
  .workspace { padding: 18px; border-radius: 26px; }
  .topbar, .controls, .result, .dropzone { align-items: stretch; flex-direction: column; }
  .brand-lockup { align-items: flex-start; }
  .brand-mark { width: 46px; height: 46px; border-radius: 16px; }
  h1 { font-size: 38px; }
  .hero-grid { grid-template-columns: 1fr; padding: 18px; }
  .metrics { grid-template-columns: 1fr; min-width: 0; }
  .metrics div { min-height: auto; }
  .upload-card { flex-direction: column; text-align: center; }
  .dropzone { min-height: 260px; padding: 24px 16px; }
  .field { min-width: 100%; }
  .button { width: 100%; }
}
"""


APP_JS = """
const dropzone = document.querySelector('#dropzone');
const fileInput = document.querySelector('#fileInput');
const pickButton = document.querySelector('#pickButton');
const extractButton = document.querySelector('#extractButton');
const stockInput = document.querySelector('#stockInput');
const fileName = document.querySelector('#fileName');
const statusPill = document.querySelector('#statusPill');
const result = document.querySelector('#result');
const resultText = document.querySelector('#resultText');
const csvLink = document.querySelector('#csvLink');
const reviewLink = document.querySelector('#reviewLink');
const preview = document.querySelector('#preview');
const previewBody = document.querySelector('#previewBody');
const previewCount = document.querySelector('#previewCount');
let selectedFile = null;
let currentJobId = null;

function setFile(file) {
  if (!file) return;
  selectedFile = file;
  fileName.textContent = file.name;
  extractButton.disabled = false;
  dropzone.classList.add('has-file');
}

pickButton.addEventListener('click', () => fileInput.click());
dropzone.addEventListener('click', (event) => {
  if (event.target !== pickButton) fileInput.click();
});
fileInput.addEventListener('change', () => setFile(fileInput.files[0]));

for (const eventName of ['dragenter', 'dragover']) {
  dropzone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropzone.classList.add('is-over');
  });
}

for (const eventName of ['dragleave', 'drop']) {
  dropzone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropzone.classList.remove('is-over');
  });
}

dropzone.addEventListener('drop', (event) => {
  const file = event.dataTransfer.files[0];
  setFile(file);
});

extractButton.addEventListener('click', async () => {
  if (!selectedFile) return;
  const form = new FormData();
  form.append('catalog', selectedFile);
  form.append('stock', stockInput.value || '1');

  statusPill.textContent = 'Extrayendo';
  statusPill.classList.add('is-working');
  statusPill.classList.remove('is-error');
  extractButton.disabled = true;
  result.hidden = true;
  preview.hidden = true;

  try {
    const response = await fetch('/api/extract', { method: 'POST', body: form });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'No se pudo extraer el catálogo.');

    statusPill.textContent = 'Completado';
    statusPill.classList.remove('is-working', 'is-error');
    resultText.textContent = `${data.count} productos extraídos de ${data.filename}.`;
    currentJobId = data.job_id;
    csvLink.href = data.csv_url;
    reviewLink.href = data.review_url;
    result.hidden = false;

    previewBody.innerHTML = '';
    for (const row of data.preview) {
      const tr = document.createElement('tr');
      const desc = row['Descripción'] || '';
      const chars = row['Características'] || '';
      const cat  = row['Categoría'] || '';
      tr.innerHTML =
        `<td>${row.ID}</td>` +
        `<td>${escapeHtml(row.SKU)}</td>` +
        `<td>${escapeHtml(row.Nombre)}</td>` +
        `<td>${escapeHtml(row['Precio normal'])}</td>` +
        `<td>${escapeHtml(desc) || '<span style="color:#bbb;font-style:italic">—</span>'}</td>` +
        `<td>${escapeHtml(chars).replace(/ \\| /g, '<br>') || '<span style="color:#bbb;font-style:italic">—</span>'}</td>` +
        `<td>${escapeHtml(cat)  || '<span style="color:#bbb;font-style:italic">—</span>'}</td>`;
      previewBody.appendChild(tr);
    }
    previewCount.textContent = `${Math.min(data.preview.length, data.count)} de ${data.count}`;
    preview.hidden = false;
  } catch (error) {
    statusPill.textContent = 'Error';
    statusPill.classList.remove('is-working');
    statusPill.classList.add('is-error');
    alert(error.message);
  } finally {
    extractButton.disabled = false;
  }
});

function escapeHtml(value) {
  return String(value || '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'
  }[char]));
}
"""


def parse_multipart(body: bytes, content_type: str) -> tuple[dict[str, str], dict[str, tuple[str, bytes]]]:
    boundary_match = re.search(r"boundary=(?P<boundary>[^;]+)", content_type)
    if not boundary_match:
        raise ValueError("No se ha encontrado el boundary del formulario.")
    boundary = boundary_match.group("boundary").strip('"').encode()
    fields: dict[str, str] = {}
    files: dict[str, tuple[str, bytes]] = {}

    for part in body.split(b"--" + boundary):
        part = part.strip()
        if not part or part == b"--":
            continue
        if part.endswith(b"--"):
            part = part[:-2].strip()
        header_blob, _, content = part.partition(b"\r\n\r\n")
        if not header_blob:
            continue
        content = content.rstrip(b"\r\n")
        headers = header_blob.decode("utf-8", errors="replace")
        disposition = next((line for line in headers.split("\r\n") if line.lower().startswith("content-disposition:")), "")
        name_match = re.search(r'name="([^"]+)"', disposition)
        if not name_match:
            continue
        name = name_match.group(1)
        filename_match = re.search(r'filename="([^"]*)"', disposition)
        if filename_match:
            filename = Path(filename_match.group(1)).name or "catalogo.pdf"
            files[name] = (filename, content)
        else:
            fields[name] = content.decode("utf-8", errors="replace")
    return fields, files


def read_preview(csv_path: Path, limit: int = 10) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=";")
        for row in reader:
            rows.append(
                {
                    "ID": row.get("ID", ""),
                    "SKU": row.get("SKU", ""),
                    "Nombre": row.get("Nombre", ""),
                    "Precio normal": row.get("Precio normal", ""),
                    "Descripción": row.get("Descripción corta", ""),
                    "Características": row.get("Características", ""),
                    "Categoría": row.get("Descripción", "").split("Categoría:")[-1].split(".")[0].strip()
                    if "Categoría:" in row.get("Descripción", "") else "",
                }
            )
            if len(rows) >= limit:
                break
    return rows


class AppHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = unquote(self.path.split("?", 1)[0])
        if path == "/":
            self.send_text(INDEX_HTML, "text/html; charset=utf-8")
        elif path == "/static/styles.css":
            self.send_text(STYLES_CSS, "text/css; charset=utf-8")
        elif path == "/static/app.js":
            self.send_text(APP_JS, "application/javascript; charset=utf-8")
        elif path.startswith("/download/"):
            self.send_download(path)
        elif path == "/api/enrich_status":
            self.send_json(ENRICH_STATE)
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if self.path == "/api/extract":
            try:
                self.handle_extract()
            except Exception as exc:
                self.send_json({"error": html.escape(str(exc))}, status=400)
        else:
            self.send_error(404)

    def handle_extract(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        content_type = self.headers.get("Content-Type", "")
        fields, files = parse_multipart(self.rfile.read(length), content_type)
        if "catalog" not in files:
            raise ValueError("Sube un archivo PDF.")

        filename, data = files["catalog"]
        if not filename.lower().endswith(".pdf"):
            raise ValueError("El archivo debe ser un PDF.")

        job_id = uuid.uuid4().hex
        job_dir = JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = job_dir / "catalogo.pdf"
        text_path = job_dir / "catalogo.txt"
        csv_path = job_dir / "productos_woocommerce.csv"
        review_path = job_dir / "productos_revision.csv"
        pdf_path.write_bytes(data)

        from extract_stihl_catalog import ensure_text

        text = ensure_text(pdf_path, text_path)
        rows = extract_catalog(text)
        stock = fields.get("stock", "1").strip() or "1"
        write_csv(rows, csv_path, stock)
        write_review(rows, review_path)

        self.send_json(
            {
                "count": len(rows),
                "filename": filename,
                "csv_url": f"/download/{job_id}/productos_woocommerce.csv",
                "review_url": f"/download/{job_id}/productos_revision.csv",
                "preview": read_preview(csv_path),
            }
        )

    def send_download(self, path: str) -> None:
        parts = path.strip("/").split("/")
        if len(parts) != 3:
            self.send_error(404)
            return
        _, job_id, filename = parts
        if not re.fullmatch(r"[a-f0-9]{32}", job_id):
            self.send_error(404)
            return
        if filename not in {"productos_woocommerce.csv", "productos_revision.csv", "productos_enriquecidos.csv"}:
            self.send_error(404)
            return
        file_path = JOBS_DIR / job_id / filename
        if not file_path.exists():
            self.send_error(404)
            return
        data = file_path.read_bytes()
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def send_text(self, text: str, content_type: str) -> None:
        data = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, payload: dict, status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.address_string()} - {format % args}")


def main() -> None:
    JOBS_DIR.mkdir(exist_ok=True)
    server = ThreadingHTTPServer((HOST, PORT), AppHandler)
    print(f"App lista en http://{HOST}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
