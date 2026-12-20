from . import auth, buildings, demo, field, household, rollcall, ws

ROUTERS = [auth.router, buildings.router, household.router, rollcall.router, field.router, ws.router]
DEMO_ROUTERS = [demo.router]
