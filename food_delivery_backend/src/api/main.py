import os
from typing import List, Optional, Dict
from datetime import datetime, timedelta
import secrets

from fastapi import FastAPI, Depends, HTTPException, status, WebSocket, WebSocketDisconnect, Query, Path
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, Field, EmailStr
from starlette.websockets import WebSocketState

# ------------------------------------------------------------------------------
# Simple in-memory storage (for demo). In real deployment, replace with database.
# ------------------------------------------------------------------------------
USERS_DB: Dict[str, Dict] = {}
RESTAURANTS_DB: Dict[str, Dict] = {}
MENUS_DB: Dict[str, List[Dict]] = {}
ORDERS_DB: Dict[str, Dict] = {}
DELIVERY_STATUS_DB: Dict[str, Dict] = {}
PAYMENTS_DB: Dict[str, Dict] = {}
TOKENS_DB: Dict[str, str] = {}  # token -> email

# Seed demo data (restaurants and menus)
def _seed_demo_data():
    if RESTAURANTS_DB:
        return
    rest1 = {
        "id": "r1",
        "name": "Saffron Spice",
        "cuisine": "Indian",
        "rating": 4.5,
        "is_open": True,
        "tags": ["spicy", "vegan options", "family"],
        "location": {"lat": 40.7128, "lng": -74.0060},
    }
    rest2 = {
        "id": "r2",
        "name": "Pasta Palace",
        "cuisine": "Italian",
        "rating": 4.3,
        "is_open": True,
        "tags": ["pasta", "vegetarian", "romantic"],
        "location": {"lat": 34.0522, "lng": -118.2437},
    }
    RESTAURANTS_DB[rest1["id"]] = rest1
    RESTAURANTS_DB[rest2["id"]] = rest2
    MENUS_DB[rest1["id"]] = [
        {"id": "m1", "name": "Butter Chicken", "price": 12.99, "description": "Creamy tomato sauce", "is_available": True},
        {"id": "m2", "name": "Chana Masala", "price": 9.99, "description": "Vegan chickpea curry", "is_available": True},
    ]
    MENUS_DB[rest2["id"]] = [
        {"id": "m3", "name": "Spaghetti Carbonara", "price": 13.99, "description": "Classic carbonara", "is_available": True},
        {"id": "m4", "name": "Margherita Pizza", "price": 11.5, "description": "Fresh basil & mozzarella", "is_available": True},
    ]


# ------------------------------------------------------------------------------
# Config via environment variables
# ------------------------------------------------------------------------------
APP_NAME = os.getenv("APP_NAME", "Food Delivery Backend")
APP_DESCRIPTION = os.getenv(
    "APP_DESCRIPTION",
    "Backend APIs for authentication, restaurant search, menus, orders, payments, and delivery tracking.",
)
APP_VERSION = os.getenv("APP_VERSION", "0.1.0")
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "*").split(",")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "120"))

# ------------------------------------------------------------------------------
# Security (Simple token-based for demo)
# ------------------------------------------------------------------------------
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

def _hash_password(pw: str) -> str:
    # For demo only; replace with proper password hashing (bcrypt/argon2) in production
    return "sha256:" + secrets.token_hex(16) + ":" + pw[::-1]

def _verify_password(pw: str, hashed: str) -> bool:
    # Demo verification; do NOT use in production
    try:
        _, _salt, reversed_pw = hashed.split(":", 2)
        return pw[::-1] == reversed_pw
    except Exception:
        return False

def _create_access_token(email: str, expires_delta: Optional[timedelta] = None) -> str:
    token = secrets.token_urlsafe(32)
    TOKENS_DB[token] = email
    return token

def _get_current_user(token: str = Depends(oauth2_scheme)) -> Dict:
    email = TOKENS_DB.get(token)
    if not email:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user = USERS_DB.get(email)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found for token")
    return user

# ------------------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------------------
class Token(BaseModel):
    access_token: str = Field(..., description="Opaque access token")
    token_type: str = Field("bearer", description="Token type")
    expires_in_minutes: int = Field(..., description="Validity duration in minutes")

class UserBase(BaseModel):
    email: EmailStr = Field(..., description="User email")

class UserRegister(UserBase):
    password: str = Field(..., min_length=6, description="User password")
    full_name: str = Field(..., description="Full name")

class UserPublic(UserBase):
    id: str = Field(..., description="User id")
    full_name: str = Field(..., description="Full name")

class RestaurantFilter(BaseModel):
    query: Optional[str] = Field(None, description="Free text search across name/cuisine/tags")
    cuisine: Optional[str] = Field(None, description="Filter by cuisine")
    is_open: Optional[bool] = Field(None, description="Filter by open/closed")
    min_rating: Optional[float] = Field(None, ge=0, le=5, description="Minimum rating 0-5")
    tags: Optional[List[str]] = Field(None, description="Filter by tags")

class Restaurant(BaseModel):
    id: str
    name: str
    cuisine: str
    rating: float
    is_open: bool
    tags: List[str]
    location: Dict[str, float]

class MenuItem(BaseModel):
    id: str
    name: str
    price: float
    description: Optional[str] = None
    is_available: bool = True

class OrderItem(BaseModel):
    menu_item_id: str = Field(..., description="Menu item id")
    quantity: int = Field(..., ge=1, description="Quantity")

class OrderCreate(BaseModel):
    restaurant_id: str = Field(..., description="Restaurant id")
    items: List[OrderItem] = Field(..., description="List of items")
    delivery_address: str = Field(..., description="Delivery address")
    notes: Optional[str] = Field(None, description="Optional notes")

class Order(BaseModel):
    id: str
    user_id: str
    restaurant_id: str
    items: List[OrderItem]
    total_amount: float
    status: str
    created_at: datetime
    delivery_address: str
    notes: Optional[str] = None
    payment_id: Optional[str] = None

class PaymentIntentCreate(BaseModel):
    order_id: str = Field(..., description="Order id to pay for")
    method: str = Field(..., description="Payment method identifier")

class PaymentResult(BaseModel):
    id: str
    order_id: str
    status: str
    amount: float
    provider: str
    created_at: datetime

class DeliveryStatus(BaseModel):
    order_id: str
    status: str
    eta_minutes: Optional[int] = None
    courier_location: Optional[Dict[str, float]] = None

# ------------------------------------------------------------------------------
# App and CORS
# ------------------------------------------------------------------------------
openapi_tags = [
    {"name": "Auth", "description": "User authentication and profile"},
    {"name": "Restaurants", "description": "Restaurant search, filters and menus"},
    {"name": "Orders", "description": "Order placement and history"},
    {"name": "Payments", "description": "Payment intents and results"},
    {"name": "Tracking", "description": "Real-time delivery tracking via WebSockets"},
    {"name": "Utils", "description": "Utility endpoints"},
]

app = FastAPI(
    title=APP_NAME,
    description=APP_DESCRIPTION,
    version=APP_VERSION,
    openapi_tags=openapi_tags,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ------------------------------------------------------------------------------
# Health
# ------------------------------------------------------------------------------
# PUBLIC_INTERFACE
@app.get("/", tags=["Utils"], summary="Health Check", description="Basic health check for the backend service.")
def health_check():
    """Return service health status."""
    return {"message": "Healthy"}

# ------------------------------------------------------------------------------
# Auth Routes
# ------------------------------------------------------------------------------
# PUBLIC_INTERFACE
@app.post("/auth/register", response_model=UserPublic, tags=["Auth"], summary="Register user", description="Create a new user account.")
def register_user(payload: UserRegister):
    """Register a new user with email, password and full name."""
    if payload.email in USERS_DB:
        raise HTTPException(status_code=400, detail="Email already registered")
    user_id = "u_" + secrets.token_hex(6)
    USERS_DB[payload.email] = {
        "id": user_id,
        "email": str(payload.email),
        "full_name": payload.full_name,
        "password_hash": _hash_password(payload.password),
        "created_at": datetime.utcnow().isoformat(),
    }
    return UserPublic(id=user_id, email=payload.email, full_name=payload.full_name)

# PUBLIC_INTERFACE
@app.post("/auth/login", response_model=Token, tags=["Auth"], summary="Login", description="Obtain an access token using email and password.")
def login(form_data: OAuth2PasswordRequestForm = Depends()):
    """Authenticate a user and return an access token."""
    user = USERS_DB.get(form_data.username)
    if not user or not _verify_password(form_data.password, user["password_hash"]):
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    token = _create_access_token(user["email"], timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    return Token(access_token=token, token_type="bearer", expires_in_minutes=ACCESS_TOKEN_EXPIRE_MINUTES)

# PUBLIC_INTERFACE
@app.get("/auth/me", response_model=UserPublic, tags=["Auth"], summary="Get current user", description="Fetch the currently authenticated user's profile.")
def get_me(current_user: Dict = Depends(_get_current_user)):
    """Return the authenticated user's public profile."""
    return UserPublic(id=current_user["id"], email=current_user["email"], full_name=current_user["full_name"])

# ------------------------------------------------------------------------------
# Restaurants and Menus
# ------------------------------------------------------------------------------
# PUBLIC_INTERFACE
@app.get("/restaurants", response_model=List[Restaurant], tags=["Restaurants"], summary="Search restaurants", description="Search and filter restaurants by query, cuisine, tags, rating, and open status.")
def list_restaurants(
    query: Optional[str] = Query(None, description="Free text search"),
    cuisine: Optional[str] = Query(None, description="Cuisine filter"),
    is_open: Optional[bool] = Query(None, description="Open status filter"),
    min_rating: Optional[float] = Query(None, ge=0, le=5, description="Minimum rating"),
    tags: Optional[List[str]] = Query(None, description="Tags to filter by"),
):
    """List or search restaurants."""
    _seed_demo_data()
    results = []
    for r in RESTAURANTS_DB.values():
        if query:
            q = query.lower()
            if q not in r["name"].lower() and q not in r["cuisine"].lower() and not any(q in t.lower() for t in r.get("tags", [])):
                continue
        if cuisine and r["cuisine"].lower() != cuisine.lower():
            continue
        if is_open is not None and r["is_open"] != is_open:
            continue
        if min_rating is not None and float(r["rating"]) < float(min_rating):
            continue
        if tags:
            if not set(map(str.lower, tags)).issubset({t.lower() for t in r.get("tags", [])}):
                continue
        results.append(Restaurant(**r))
    return results

# PUBLIC_INTERFACE
@app.get("/restaurants/{restaurant_id}", response_model=Restaurant, tags=["Restaurants"], summary="Get restaurant", description="Get a single restaurant by id.")
def get_restaurant(restaurant_id: str = Path(..., description="Restaurant id")):
    """Fetch a restaurant by id."""
    _seed_demo_data()
    r = RESTAURANTS_DB.get(restaurant_id)
    if not r:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    return Restaurant(**r)

# PUBLIC_INTERFACE
@app.get("/restaurants/{restaurant_id}/menu", response_model=List[MenuItem], tags=["Restaurants"], summary="Get menu", description="Get menu items for a restaurant.")
def get_menu(restaurant_id: str = Path(..., description="Restaurant id")):
    """Fetch menu items for a restaurant."""
    _seed_demo_data()
    if restaurant_id not in RESTAURANTS_DB:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    items = MENUS_DB.get(restaurant_id, [])
    return [MenuItem(**i) for i in items]

# ------------------------------------------------------------------------------
# Orders
# ------------------------------------------------------------------------------
def _calculate_total(restaurant_id: str, items: List[OrderItem]) -> float:
    menu = {m["id"]: m for m in MENUS_DB.get(restaurant_id, [])}
    total = 0.0
    for i in items:
        m = menu.get(i.menu_item_id)
        if not m or not m.get("is_available", True):
            raise HTTPException(status_code=400, detail=f"Menu item unavailable: {i.menu_item_id}")
        total += float(m["price"]) * int(i.quantity)
    return round(total, 2)

# PUBLIC_INTERFACE
@app.post("/orders", response_model=Order, tags=["Orders"], summary="Place order", description="Create a new order for the current user.")
def place_order(payload: OrderCreate, current_user: Dict = Depends(_get_current_user)):
    """Place a new order and return the created order."""
    _seed_demo_data()
    if payload.restaurant_id not in RESTAURANTS_DB:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    if not payload.items:
        raise HTTPException(status_code=400, detail="Order must contain items")
    total = _calculate_total(payload.restaurant_id, payload.items)
    order_id = "o_" + secrets.token_hex(8)
    order = {
        "id": order_id,
        "user_id": current_user["id"],
        "restaurant_id": payload.restaurant_id,
        "items": [i.model_dump() for i in payload.items],
        "total_amount": total,
        "status": "pending_payment",
        "created_at": datetime.utcnow(),
        "delivery_address": payload.delivery_address,
        "notes": payload.notes,
        "payment_id": None,
    }
    ORDERS_DB[order_id] = order
    # initialize delivery status
    DELIVERY_STATUS_DB[order_id] = {"order_id": order_id, "status": "created", "eta_minutes": None, "courier_location": None}
    return Order(**order)

# PUBLIC_INTERFACE
@app.get("/orders", response_model=List[Order], tags=["Orders"], summary="List my orders", description="List order history for the current user.")
def list_my_orders(current_user: Dict = Depends(_get_current_user)):
    """List all orders for the current user."""
    res = [Order(**o) for o in ORDERS_DB.values() if o["user_id"] == current_user["id"]]
    # Sort by created_at desc
    res.sort(key=lambda x: x.created_at, reverse=True)
    return res

# PUBLIC_INTERFACE
@app.get("/orders/{order_id}", response_model=Order, tags=["Orders"], summary="Get order", description="Get an order by id for the current user.")
def get_order(order_id: str, current_user: Dict = Depends(_get_current_user)):
    """Return an order if it belongs to the current user."""
    o = ORDERS_DB.get(order_id)
    if not o or o["user_id"] != current_user["id"]:
        raise HTTPException(status_code=404, detail="Order not found")
    return Order(**o)

# ------------------------------------------------------------------------------
# Payments (Mock Integration)
# ------------------------------------------------------------------------------
# PUBLIC_INTERFACE
@app.post("/payments/intents", response_model=PaymentResult, tags=["Payments"], summary="Create payment intent", description="Create a mock payment intent for an order.")
def create_payment_intent(payload: PaymentIntentCreate, current_user: Dict = Depends(_get_current_user)):
    """Create a mock payment, mark order as paid, and return payment result."""
    order = ORDERS_DB.get(payload.order_id)
    if not order or order["user_id"] != current_user["id"]:
        raise HTTPException(status_code=404, detail="Order not found")
    if order["status"] not in ("pending_payment", "payment_failed"):
        raise HTTPException(status_code=400, detail=f"Order cannot be paid in status {order['status']}")
    payment_id = "pay_" + secrets.token_hex(8)
    status_result = "succeeded"
    provider = payload.method or "mock"
    payment = {
        "id": payment_id,
        "order_id": order["id"],
        "status": status_result,
        "amount": order["total_amount"],
        "provider": provider,
        "created_at": datetime.utcnow(),
    }
    PAYMENTS_DB[payment_id] = payment
    # update order
    order["status"] = "paid"
    order["payment_id"] = payment_id
    ORDERS_DB[order["id"]] = order
    # update delivery status with ETA
    DELIVERY_STATUS_DB[order["id"]] = {
        "order_id": order["id"],
        "status": "preparing",
        "eta_minutes": 30,
        "courier_location": None,
    }
    return PaymentResult(**payment)

# ------------------------------------------------------------------------------
# Real-time Delivery Tracking (WebSocket)
# ------------------------------------------------------------------------------
class ConnectionManager:
    """Manage WebSocket connections per order id."""
    def __init__(self):
        self.active_connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, order_id: str, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.setdefault(order_id, []).append(websocket)

    def disconnect(self, order_id: str, websocket: WebSocket):
        conns = self.active_connections.get(order_id, [])
        if websocket in conns:
            conns.remove(websocket)

    async def broadcast(self, order_id: str, message: Dict):
        conns = self.active_connections.get(order_id, [])
        for ws in list(conns):
            if ws.application_state != WebSocketState.CONNECTED:
                self.disconnect(order_id, ws)
                continue
            await ws.send_json(message)

manager = ConnectionManager()

# PUBLIC_INTERFACE
@app.get("/tracking/usage", tags=["Tracking"], summary="WebSocket usage", description="Documentation for connecting to the tracking WebSocket.")
def tracking_usage():
    """Provide usage notes for WebSocket tracking."""
    return {
        "websocket_endpoint": "/ws/tracking/{order_id}",
        "notes": "Connect via WebSocket to receive real-time delivery updates for the given order_id.",
        "message_format": {"type": "delivery_update", "payload": DeliveryStatus.model_json_schema()},
    }

# PUBLIC_INTERFACE
@app.websocket("/ws/tracking/{order_id}")
async def ws_tracking(websocket: WebSocket, order_id: str):
    """
    WebSocket endpoint for real-time delivery tracking.

    - Connect clients to receive push updates for a given order_id.
    - Server broadcasts DeliveryStatus JSON payloads as status changes occur.
    """
    await manager.connect(order_id, websocket)
    try:
        # On connect, send the latest known status
        current = DELIVERY_STATUS_DB.get(order_id)
        if current:
            await websocket.send_json({"type": "delivery_update", "payload": current})
        while True:
            # For demo: accept any incoming message to keep the connection alive.
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(order_id, websocket)

# ------------------------------------------------------------------------------
# Delivery status REST
# ------------------------------------------------------------------------------
# PUBLIC_INTERFACE
@app.get("/tracking/{order_id}", response_model=DeliveryStatus, tags=["Tracking"], summary="Get delivery status", description="Get the current delivery status for an order.")
def get_delivery_status(order_id: str, current_user: Dict = Depends(_get_current_user)):
    """Return the current delivery status for an order if user owns it."""
    order = ORDERS_DB.get(order_id)
    if not order or order["user_id"] != current_user["id"]:
        raise HTTPException(status_code=404, detail="Order not found")
    st = DELIVERY_STATUS_DB.get(order_id)
    if not st:
        raise HTTPException(status_code=404, detail="No delivery status")
    return DeliveryStatus(**st)

# PUBLIC_INTERFACE
@app.post("/tracking/{order_id}/simulate", response_model=DeliveryStatus, tags=["Tracking"], summary="Simulate delivery update", description="Simulate a delivery status update and broadcast via WebSocket (demo only).")
def simulate_delivery_update(
    order_id: str,
    status_str: str = Query(..., description="New status, e.g., 'out_for_delivery'"),
    eta_minutes: Optional[int] = Query(None, description="New ETA in minutes"),
    lat: Optional[float] = Query(None, description="Courier latitude"),
    lng: Optional[float] = Query(None, description="Courier longitude"),
    current_user: Dict = Depends(_get_current_user),
):
    """Simulate a delivery status update and broadcast to WebSocket subscribers."""
    order = ORDERS_DB.get(order_id)
    if not order or order["user_id"] != current_user["id"]:
        raise HTTPException(status_code=404, detail="Order not found")
    courier_location = None
    if lat is not None and lng is not None:
        courier_location = {"lat": lat, "lng": lng}
    st = {
        "order_id": order_id,
        "status": status_str,
        "eta_minutes": eta_minutes,
        "courier_location": courier_location,
    }
    DELIVERY_STATUS_DB[order_id] = st
    # Broadcast (fire and forget)
    try:
        import anyio
        anyio.from_thread.run(manager.broadcast, order_id, {"type": "delivery_update", "payload": st})
    except Exception:
        # In non-async context without anyio running loop, ignore broadcast errors in demo
        pass
    return DeliveryStatus(**st)
