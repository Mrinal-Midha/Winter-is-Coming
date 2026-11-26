"""Shared constants. Ports 8101-8105 (port 8000 is left free for the pipeline preview server)."""
PORTS = {"gateway": 8101, "orders": 8102, "payments": 8103, "inventory": 8104, "db": 8105}
HOST = "127.0.0.1"
SERVICES = ["db", "payments", "inventory", "orders", "gateway"]  # start order: dependencies first
