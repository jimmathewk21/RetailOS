RETAIL_MIGRATION = (
    "ALTER TABLE stores ADD COLUMN city TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE stores ADD COLUMN region TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE stores ADD COLUMN active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))",
    """CREATE TABLE products (
        id TEXT PRIMARY KEY NOT NULL,
        sku TEXT NOT NULL UNIQUE COLLATE NOCASE,
        name TEXT NOT NULL CHECK (length(trim(name)) > 0),
        category TEXT NOT NULL CHECK (length(trim(category)) > 0),
        cost_minor INTEGER NOT NULL CHECK (cost_minor BETWEEN 0 AND 100000000),
        price_minor INTEGER NOT NULL CHECK (price_minor BETWEEN 0 AND 100000000),
        active INTEGER NOT NULL CHECK (active IN (0, 1))
    ) STRICT""",
    "CREATE INDEX product_category ON products(category COLLATE NOCASE, active, sku)",
    """CREATE TABLE customers (
        id TEXT PRIMARY KEY NOT NULL,
        name TEXT NOT NULL CHECK (length(trim(name)) > 0),
        contact TEXT NOT NULL DEFAULT '',
        registered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        active INTEGER NOT NULL CHECK (active IN (0, 1))
    ) STRICT""",
    "CREATE INDEX customer_name ON customers(name COLLATE NOCASE, id)",
    """CREATE TABLE inventory (
        store_id TEXT NOT NULL REFERENCES stores(id),
        product_id TEXT NOT NULL REFERENCES products(id),
        quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity BETWEEN 0 AND 1000000000),
        threshold INTEGER NOT NULL DEFAULT 0 CHECK (threshold BETWEEN 0 AND 1000000000),
        PRIMARY KEY (store_id, product_id)
    ) STRICT""",
    """CREATE TABLE orders (
        id TEXT PRIMARY KEY NOT NULL,
        store_id TEXT NOT NULL REFERENCES stores(id),
        customer_id TEXT REFERENCES customers(id),
        customer_name TEXT,
        actor_id TEXT NOT NULL REFERENCES users(id),
        request_id TEXT NOT NULL,
        request_payload TEXT NOT NULL,
        total_minor INTEGER NOT NULL CHECK (total_minor >= 0),
        posted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (store_id, request_id)
    ) STRICT""",
    "CREATE INDEX order_by_store ON orders(store_id, posted_at DESC, id DESC)",
    """CREATE TABLE order_items (
        order_id TEXT NOT NULL REFERENCES orders(id),
        product_id TEXT NOT NULL REFERENCES products(id),
        sku TEXT NOT NULL,
        name TEXT NOT NULL,
        quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 10000),
        price_minor INTEGER NOT NULL CHECK (price_minor BETWEEN 0 AND 100000000),
        cost_minor INTEGER NOT NULL CHECK (cost_minor BETWEEN 0 AND 100000000),
        PRIMARY KEY (order_id, product_id)
    ) STRICT""",
    """CREATE TABLE order_reversals (
        id TEXT PRIMARY KEY NOT NULL,
        order_id TEXT NOT NULL UNIQUE REFERENCES orders(id),
        actor_id TEXT NOT NULL REFERENCES users(id),
        reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
        reversed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) STRICT""",
    """CREATE TABLE inventory_movements (
        id TEXT PRIMARY KEY NOT NULL,
        store_id TEXT NOT NULL,
        product_id TEXT NOT NULL,
        quantity INTEGER NOT NULL CHECK (quantity <> 0),
        balance_after INTEGER NOT NULL CHECK (balance_after >= 0),
        kind TEXT NOT NULL CHECK (kind IN ('opening', 'receipt', 'adjustment', 'sale', 'reversal')),
        reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
        reference TEXT NOT NULL CHECK (length(trim(reference)) > 0),
        actor_id TEXT NOT NULL REFERENCES users(id),
        order_id TEXT REFERENCES orders(id),
        request_id TEXT,
        recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (store_id, product_id) REFERENCES inventory(store_id, product_id),
        UNIQUE (store_id, request_id),
        UNIQUE (order_id, product_id, kind),
        CHECK ((kind IN ('sale', 'reversal')) = (order_id IS NOT NULL)),
        CHECK (kind = 'adjustment' OR (kind = 'sale' AND quantity < 0)
               OR (kind IN ('opening', 'receipt', 'reversal') AND quantity > 0))
    ) STRICT""",
    "CREATE INDEX movement_by_store ON inventory_movements(store_id, recorded_at DESC, id DESC)",
    "CREATE INDEX movement_by_product ON inventory_movements(store_id, product_id)",
    """CREATE TABLE retail_events (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        id TEXT NOT NULL UNIQUE,
        kind TEXT NOT NULL CHECK (kind IN ('order.posted', 'order.reversed', 'inventory.changed')),
        version INTEGER NOT NULL CHECK (version > 0),
        store_id TEXT NOT NULL REFERENCES stores(id),
        order_id TEXT REFERENCES orders(id),
        movement_id TEXT REFERENCES inventory_movements(id),
        recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CHECK ((kind = 'inventory.changed' AND movement_id IS NOT NULL AND order_id IS NULL)
               OR (kind IN ('order.posted', 'order.reversed') AND order_id IS NOT NULL AND movement_id IS NULL)),
        UNIQUE (kind, order_id),
        UNIQUE (movement_id)
    ) STRICT""",
    """CREATE TABLE demo_installation (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        installed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) STRICT""",
    "INSERT INTO permissions VALUES ('orders.reverse')",
    "INSERT INTO role_permissions VALUES ('manager', 'orders.reverse')",
)
