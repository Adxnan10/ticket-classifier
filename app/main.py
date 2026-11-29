from fastapi import FastAPI

from app.api import router

app = FastAPI(title="Ticket Classifier")

# TODO: wire lifespan (DB init, crash recovery, background worker, graceful shutdown)
# TODO: register uniform error handlers

app.include_router(router)
