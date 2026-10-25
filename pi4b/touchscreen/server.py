import httpx
import uvicorn
import os
from fastapi import FastAPI, Request, Response, HTTPException
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

app = FastAPI(title="Touchscreen UI Proxy")
DAEMON_URL = "http://127.0.0.1:8085"
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
APPS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "apps"))
ALLOWED_APP_ASSET_EXTENSIONS = {".html", ".js", ".css", ".svg", ".png", ".jpg", ".jpeg"}

client = httpx.AsyncClient(base_url=DAEMON_URL)

@app.middleware("http")
async def disable_static_cache(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.endswith((".html", ".js", ".css")):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response

@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy_api(request: Request, path: str):
    """Proxies all /api/* requests directly to the backend daemon on port 8085."""
    url = httpx.URL(path=f"/api/{path}", query=request.url.query.encode("utf-8"))
    
    # Forward the request
    req = client.build_request(
        request.method, 
        url, 
        headers=request.headers.raw, 
        content=request.stream()
    )
    
    r = await client.send(req, stream=True)
    return StreamingResponse(
        content=r.aiter_raw(),
        status_code=r.status_code,
        headers=r.headers,
        background=BackgroundTask(r.aclose),
    )

@app.get("/app_assets/{app_folder}/{asset_path:path}")
async def serve_app_asset(app_folder: str, asset_path: str):
    """Dynamically serves per-app HTML views and JS modules from pi4b/apps/<app_folder>/."""
    ext = os.path.splitext(asset_path)[1].lower()
    if ext not in ALLOWED_APP_ASSET_EXTENSIONS:
        raise HTTPException(status_code=403, detail=f"Asset extension '{ext}' is not allowed")

    target_path = os.path.abspath(os.path.join(APPS_DIR, app_folder, asset_path))
    if not target_path.startswith(APPS_DIR + os.sep) or not os.path.isfile(target_path):
        raise HTTPException(status_code=404, detail=f"App asset not found: {app_folder}/{asset_path}")

    media_type = None
    if ext == ".js":
        media_type = "application/javascript"
    elif ext == ".html":
        media_type = "text/html"
    elif ext == ".css":
        media_type = "text/css"

    return FileResponse(
        target_path,
        media_type=media_type,
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"}
    )

# Serve the core shell static UI files (HTML, CSS, JS) at the root
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")

if __name__ == "__main__":
    print(f"Starting Touchscreen Server on port 8082, proxying /api to {DAEMON_URL}")
    uvicorn.run("server:app", host="0.0.0.0", port=8082, reload=False)
