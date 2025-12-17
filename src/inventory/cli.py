from __future__ import annotations

import argparse
import logging

from .config import AppConfig
from .exceptions import (
    DataImportError,
    DatabaseError,
    InventoryError,
    ValidationError,
)
from .logging_conf import configure_logging
from .services import InventoryManager
from .utils import (
    format_table,
    to_float,
    to_int,
    validate_non_empty,
    validate_quantity,
    validate_sku,
    validate_unit_price_ht,
    validate_vat_rate,
)

logger = logging.getLogger(__name__)


def _prompt(text: str) -> str:
    return input(text).strip()


def print_menu() -> None:
    print("\n=== Gestion de stock (JSON → SQLite) ===")
    print("1) Initialiser le stock (depuis un JSON)")
    print("2) Afficher l’inventaire")
    print("3) Ajouter un produit")
    print("4) Modifier un produit   (Optionnel)")
    print("5) Supprimer un produit")
    print("6) Vendre un produit")
    print("7) Tableau de bord")
    print("8) Quitter")


def render_inventory_table(products) -> str:
    headers = ["ID", "SKU", "Nom", "Catégorie", "Prix HT", "TVA", "Prix TTC", "Stock"]
    rows = []
    for p in products:
        unit_ttc = round(p.unit_price_ht * (1 + p.vat_rate), 2)
        rows.append([
            str(p.id or ""),
            p.sku,
            p.name,
            p.category,
            f"{p.unit_price_ht:.2f}",
            f"{p.vat_rate:.2f}",
            f"{unit_ttc:.2f}",
            str(p.quantity),
        ])
    return format_table(headers, rows)


def action_initialize(app: InventoryManager) -> None:
    default_path = "data/initial_stock.json"
    path = _prompt(f"Chemin du JSON d'initialisation [{default_path}] : ")
    path = path or default_path
    count = app.initialize_from_json(path, reset=True)
    print(f" Initialisation réussie : {count} produit(s) importé(s).")


def action_list_inventory(app: InventoryManager) -> None:
    products = app.list_inventory()
    if not products:
        print("(inventaire vide)")
        return
    print("\n" + render_inventory_table(products))


def action_add_product(app: InventoryManager) -> None:
    """Option 3 — Ajouter un produit."""
    print("\n--- Ajouter un produit ---")
    sku = validate_sku(_prompt("SKU (ex: P001) : "))
    name = validate_non_empty(_prompt("Nom du produit : "), "Nom")
    category = validate_non_empty(_prompt("Catégorie : "), "Catégorie")

    unit_price_ht = validate_unit_price_ht(
        to_float(_prompt("Prix unitaire HT (ex: 12.50) : "), "Prix unitaire HT")
    )
    quantity = validate_quantity(
        to_int(_prompt("Quantité en stock (ex: 10) : "), "Quantité"),
        allow_zero=True,
    )

    vat_input = _prompt("TVA (0.20 par défaut) [Entrée=defaut] : ")
    vat_rate = validate_vat_rate(to_float(vat_input, "TVA")) if vat_input else 0.20

    new_id = app.add_product(sku, name, category, unit_price_ht, quantity, vat_rate)
    print(f" Produit ajouté avec succès : id={new_id} • sku={sku}")


def action_delete_product(app: InventoryManager) -> None:
    """Option 5 — Supprimer un produit."""
    print("\n--- Supprimer un produit ---")
    sku = _prompt("SKU du produit à supprimer : ")
    confirm = _prompt(f"Confirmer la suppression de {sku} ? (y/n) : ")
    if confirm.lower() == 'y':
        app.delete_product(sku)
        print(f" Produit {sku} supprimé (si existant et non lié à une vente).")


def action_sell_product(app: InventoryManager) -> None:
    """Option 6 — Vendre un produit (Transaction atomique)."""
    print("\n--- Enregistrer une vente ---")
    sku = _prompt("SKU du produit : ")
    qty = to_int(_prompt("Quantité vendue : "), "Quantité")
    
    # Le service gère les calculs et la transaction SQL
    sale = app.sell_product(sku, qty)
    print(f" Vente réussie ! Total TTC : {sale.total_ttc:.2f} €")


def action_show_dashboard(app: InventoryManager) -> None:
    """Option 7 — Tableau de bord des ventes."""
    print("\n--- Tableau de bord des ventes ---")
    stats = app.get_dashboard_stats()
    
    if stats["count"] == 0:
        print("Aucune vente enregistrée pour le moment.")
    else:
        print(f"Nombre de ventes        : {stats['count']}")
        print(f"Quantité totale vendue : {stats['total_qty']}")
        print("-" * 30)
        print(f"Chiffre d'Affaires HT  : {stats['ca_ht']:.2f} €")
        print(f"TVA totale collectée   : {stats['total_vat']:.2f} €")
        print(f"Chiffre d'Affaires TTC : {stats['ca_ttc']:.2f} €")




def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Inventory CLI — starter kit")
    p.add_argument("--db", default="data/inventory.db", help="Chemin du fichier SQLite (.db)")
    p.add_argument("--log-level", default="INFO", help="DEBUG/INFO/WARNING/ERROR")
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    configure_logging(log_level=args.log_level)
    config = AppConfig(db_path=args.db)
    app = InventoryManager(config)

    logger.info("App started with db=%s", config.db_path)

    while True:
        try:
            print_menu()
            choice = _prompt("Votre choix (1-8) : ")

            if choice == "1":
                action_initialize(app)
            elif choice == "2":
                action_list_inventory(app)
            elif choice == "3":
                action_add_product(app)
            elif choice == "4":
                print("Note: La modification n'est pas implémentée (optionnelle).")
            elif choice == "5":
                action_delete_product(app)
            elif choice == "6":
                action_sell_product(app)
            elif choice == "7":
                action_show_dashboard(app)
            elif choice == "8":
                print("Au revoir.")
                return 0
            else:
                print("Choix invalide. Veuillez saisir un nombre entre 1 et 8.")

        except (ValidationError, DataImportError) as e:
            print(f" Erreur: {e}")
        except DatabaseError as e:
            print(f" Erreur base de données: {e}")
        except InventoryError as e:
            print(f" Erreur: {e}")
        except KeyboardInterrupt:
            print("\nInterruption utilisateur. Au revoir.")
            return 130
        except Exception:
            logger.exception("Unexpected error")
            print(" Erreur inattendue. Consultez le fichier de logs.")
            return 1