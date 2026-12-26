from fastapi import FastAPI
from routers import orders, tracking, cancellations


app = FastAPI(
    title="Customer Support Voice Agent API",
    description="Backend APIs for customer support operations",
    version="1.0.0"
)


# Register API routers
app.include_router(orders.router)
app.include_router(tracking.router)
app.include_router(cancellations.router)


@app.get("/")
def home():
    return {
        "message": "Customer Support API is running"
    }