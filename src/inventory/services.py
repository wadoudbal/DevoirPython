from __future__ import annotations
import logging
from typing import List, Optional

from .config import AppConfig
from .models import Product, Sale, now_iso  # Ajout de Sale ici
from .repository import SQLiteRepository
from .utils import load_initial_json
from .exceptions import DatabaseError, ValidationError

logger = logging.getLogger(__name__)

class InventoryManager:
    """Service principal du domaine 'stock'."""

    def __init__(self, config: AppConfig, repo: Optional[SQLiteRepository] = None) -> None:
        self.config = config
        self.repo = repo or SQLiteRepository(config.db_path)

    def initialize_from_json(self, json_path: str, reset: bool = True) -> int:
        """Initialise la DB depuis un JSON."""
        logger.info("Initialization requested from JSON: %s", json_path)
        payload = load_initial_json(json_path)
        products = payload["products"]

        if reset:
            self.repo.reset_and_create_schema()
        else:
            self.repo.create_schema_if_needed()

        count = 0
        for p in products:
            prod = Product(
                sku=p["sku"],
                name=p["name"],
                category=p["category"],
                unit_price_ht=p["unit_price_ht"],
                quantity=p["quantity"],
                vat_rate=p["vat_rate"],
                created_at=now_iso(),
            )
            self.repo.insert_product(prod)
            count += 1
        return count

    def list_inventory(self) -> List[Product]:
        """Retourne la liste des produits (inventaire)."""
        self.repo.create_schema_if_needed()
        return self.repo.list_products()

    def add_product(self, sku: str, name: str, category: str, unit_price_ht: float, 
                    quantity: int, vat_rate: float = 0.20) -> int:
        """Ajoute un produit avec gestion d'erreur."""
        self.repo.create_schema_if_needed()
        p = Product(sku=sku, name=name, category=category, unit_price_ht=unit_price_ht,
                    quantity=quantity, vat_rate=vat_rate, created_at=now_iso())
        try:
            return self.repo.insert_product(p)
        except DatabaseError as e:
            if "UNIQUE" in str(e) or "violée" in str(e):
                raise ValidationError(f"Le SKU '{sku}' existe déjà.")
            raise

    def delete_product(self, sku: str) -> None:
        """Supprime un produit via le repository."""
        self.repo.delete_product(sku)

    def sell_product(self, sku: str, qty: int) -> Sale:
        """Logique de vente avec calculs et transaction."""
        p = self.repo.get_product_by_sku(sku)
        if not p:
            raise ValidationError(f"Produit {sku} inconnu.")
        if p.quantity < qty:
            raise ValidationError(f"Stock insuffisant ({p.quantity} dispos).")

        # Calculs Scénario 4
        t_ht = round(p.unit_price_ht * qty, 2)
        t_vat = round(t_ht * p.vat_rate, 2)
        t_ttc = round(t_ht + t_vat, 2)

        # Transaction SQL
        self.repo.record_sale_transaction(p.id, sku, qty, p.unit_price_ht, p.vat_rate, t_ht, t_vat, t_ttc)
        
        return Sale(p.id, sku, qty, p.unit_price_ht, p.vat_rate, t_ht, t_vat, t_ttc, now_iso())

    def get_dashboard_stats(self) -> dict:
        """Récupère les agrégations pour le dashboard."""
        return self.repo.get_dashboard_aggregates()