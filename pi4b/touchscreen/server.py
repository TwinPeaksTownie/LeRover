import httpx
import uvicorn
import os
from fastapi import FastAPI, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

app = FastAPI(title="Touchscreen UI Proxy")
DAEMON_URL = "http://127.0.0.1:8085"
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

client = httpx.AsyncClient(base_url=DAEMON_URL)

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

# Serve the static UI files (HTML, CSS, JS) at the root
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")

if __name__ == "__main__":
    print(f"Starting Touchscreen Server on port 8082, proxying /api to {DAEMON_URL}")
    uvicorn.run("server:app", host="0.0.0.0", port=8082, reload=False)
