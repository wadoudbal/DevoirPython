from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from typing import Iterable, List, Optional

from .exceptions import DatabaseError, ValidationError
from .models import Product, now_iso

logger = logging.getLogger(__name__)

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sku TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  category TEXT NOT NULL,
  unit_price_ht REAL NOT NULL CHECK(unit_price_ht >= 0),
  vat_rate REAL NOT NULL DEFAULT 0.20 CHECK(vat_rate >= 0 AND vat_rate <= 1),
  quantity INTEGER NOT NULL CHECK(quantity >= 0),
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sales (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_id INTEGER NOT NULL,
  sku TEXT NOT NULL,
  quantity INTEGER NOT NULL CHECK(quantity > 0),
  unit_price_ht REAL NOT NULL CHECK(unit_price_ht >= 0),
  vat_rate REAL NOT NULL CHECK(vat_rate >= 0 AND vat_rate <= 1),
  total_ht REAL NOT NULL CHECK(total_ht >= 0),
  total_vat REAL NOT NULL CHECK(total_vat >= 0),
  total_ttc REAL NOT NULL CHECK(total_ttc >= 0),
  sold_at TEXT NOT NULL,
  FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_products_sku ON products(sku);
CREATE INDEX IF NOT EXISTS idx_products_category ON products(category);
CREATE INDEX IF NOT EXISTS idx_sales_sku ON sales(sku);
"""

class SQLiteRepository:
    """Repository SQLite complet gérant le stockage des produits et des ventes."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    @contextmanager
    def connect(self) -> Iterable[sqlite3.Connection]:
        """Gère la connexion à la base de données avec activation des clés étrangères."""
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn
        except sqlite3.Error as e:
            raise DatabaseError(f"Erreur de connexion SQLite: {e}") from e
        finally:
            conn.close()

    # --- INITIALISATION ---

    def reset_and_create_schema(self) -> None:
        """Remise à zéro complète de la base de données."""
        with self.connect() as conn:
            try:
                conn.execute("DROP TABLE IF EXISTS sales")
                conn.execute("DROP TABLE IF EXISTS products")
                conn.executescript(SCHEMA_SQL)
                conn.commit()
                logger.info("DB reset + schema created.")
            except sqlite3.Error as e:
                conn.rollback()
                raise DatabaseError(f"Erreur lors du reset: {e}")

    def create_schema_if_needed(self) -> None:
        """Initialise les tables si elles n'existent pas."""
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            conn.commit()


    def list_products(self) -> List[Product]:
        """Récupère tous les produits classés par SKU."""
        with self.connect() as conn:
            cur = conn.execute("SELECT * FROM products ORDER BY sku ASC")
            return [Product(
                id=row["id"], sku=row["sku"], name=row["name"], category=row["category"],
                unit_price_ht=row["unit_price_ht"], vat_rate=row["vat_rate"],
                quantity=row["quantity"], created_at=row["created_at"]
            ) for row in cur.fetchall()]

    def get_product_by_sku(self, sku: str) -> Optional[Product]:
        """Récupère un produit spécifique via son SKU."""
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM products WHERE sku = ?", (sku,)).fetchone()
            if not row: return None
            return Product(
                id=row["id"], sku=row["sku"], name=row["name"], category=row["category"],
                unit_price_ht=row["unit_price_ht"], vat_rate=row["vat_rate"],
                quantity=row["quantity"], created_at=row["created_at"]
            )

   

    def insert_product(self, p: Product) -> int:
        """Insère un nouveau produit et retourne son ID."""
        with self.connect() as conn:
            try:
                cur = conn.execute(
                    "INSERT INTO products(sku,name,category,unit_price_ht,vat_rate,quantity,created_at) VALUES(?,?,?,?,?,?,?)",
                    (p.sku, p.name, p.category, p.unit_price_ht, p.vat_rate, p.quantity, p.created_at or now_iso())
                )
                conn.commit()
                return cur.lastrowid
            except sqlite3.IntegrityError as e:
                conn.rollback()
                raise DatabaseError(f"SKU '{p.sku}' déjà existant.")

    def delete_product(self, sku: str) -> bool:
        """Supprime un produit avec gestion de la contrainte ON DELETE RESTRICT."""
        with self.connect() as conn:
            try:
                cur = conn.execute("DELETE FROM products WHERE sku = ?", (sku,))
                conn.commit()
                if cur.rowcount == 0:
                    raise ValidationError(f"Produit {sku} introuvable.")
                return True
            except sqlite3.IntegrityError:
                conn.rollback()
                raise ValidationError("Suppression impossible : ce produit est lié à des ventes.")

   

    def record_sale_transaction(self, p_id: int, sku: str, qty: int, price_ht: float, 
                               vat: float, t_ht: float, t_vat: float, t_ttc: float) -> None:
        """
        Gère la vente de manière atomique :
        1. Décrémente le stock dans 'products'
        2. Insère la ligne dans 'sales'
        """
        
        with self.connect() as conn:
            try:
            
                conn.execute("UPDATE products SET quantity = quantity - ? WHERE id = ?", (qty, p_id))
                
            
                conn.execute("""
                    INSERT INTO sales (product_id, sku, quantity, unit_price_ht, vat_rate, 
                                     total_ht, total_vat, total_ttc, sold_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (p_id, sku, qty, price_ht, vat, t_ht, t_vat, t_ttc, now_iso()))
                
                conn.commit()
            except sqlite3.Error as e:
                conn.rollback()
                raise DatabaseError(f"Transaction de vente échouée : {e}")



    def get_dashboard_aggregates(self) -> dict:
        """Récupère les indicateurs clés de performance (KPI)."""
        with self.connect() as conn:
            row = conn.execute("""
                SELECT COUNT(*), SUM(quantity), SUM(total_ht), SUM(total_vat), SUM(total_ttc) FROM sales
            """).fetchone()
            return {
                "count": row[0] or 0,
                "total_qty": row[1] or 0,
                "ca_ht": row[2] or 0.0,
                "total_vat": row[3] or 0.0,
                "ca_ttc": row[4] or 0.0
            }