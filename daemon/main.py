import uvicorn
from fastapi import FastAPI
from contextlib import asynccontextmanager

from .drivetrain_backend import DrivetrainBackend
from .servo_backend import ServoBackend
from .app_manager import AppManager
from .routers import motors, apps, system

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: initialize hardware loops
    from pathlib import Path
    config_path = str(Path(__file__).resolve().parents[1] / "config")
    drivetrain = DrivetrainBackend(config_dir=config_path)
    servos = ServoBackend(config_dir=config_path)
    app_manager = AppManager()
    
    app.state.drivetrain = drivetrain
    app.state.servos = servos
    app.state.app_manager = app_manager
    
    # 2. Take Control of Drivetrain & Servos (Locks are acquired inside their respective classes)
    # 3. Open Communication Lines (Spin up the 25Hz/50Hz loops)
    drivetrain.start()
    servos.start()
    
    yield
    
    # Shutdown: cleanly close loops and stop hardware
    drivetrain.stop()
    servos.stop()

app = FastAPI(title="Hardware Daemon API", lifespan=lifespan)

# Mount REST endpoints for the Two-Process Boundary
app.include_router(motors.router, prefix="/api")
app.include_router(apps.router, prefix="/api")
app.include_router(system.router, prefix="/api")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8085)
    args = parser.parse_args()
    
    print(f"Starting Hardware Daemon on port {args.port}...")
    uvicorn.run("daemon.main:app", host="0.0.0.0", port=args.port, reload=False)
