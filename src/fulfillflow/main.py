from fastapi import FastAPI

from fulfillflow.modules.organizations.router import (
    router as organizations_router,
)
from fulfillflow.modules.users.router import router as users_router

app = FastAPI(title="FulfillFlow API", version="0.1.0")


@app.get("/health")
def health_check():
    return {"status": "ok"}


app.include_router(users_router)
app.include_router(organizations_router)

from fulfillflow.commerce.router import router as commerce_router
app.include_router(commerce_router)
