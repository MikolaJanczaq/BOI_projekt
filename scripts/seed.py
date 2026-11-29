"""Idempotent seed script (v1: 3 demo user accounts + 5 IT categories).

Run with: ``python -m scripts.seed``
Extended in Iteration 11 with 12 RAG-indexed historical tickets and embeddings.
"""

from dataclasses import dataclass

from app.core.config import settings
from app.core.database import Base, SessionLocal, engine
import app.models  # noqa: F401 - register ORM models before create_all
from app.models.enums import UserRole
from app.repositories import CategoryRepository, UserRepository
from app.services import AdminService


@dataclass(frozen=True)
class SeedUserSpec:
    """Declarative specification of a demo user account."""

    email: str
    full_name: str
    password: str
    role: UserRole


@dataclass(frozen=True)
class SeedCategorySpec:
    """Declarative specification of a default IT helpdesk category."""

    name: str
    description: str


SEED_USERS: tuple[SeedUserSpec, ...] = (
    SeedUserSpec(
        email="admin@helpdesk.local",
        full_name="Anna Kowalska (Admin)",
        password="Admin123!",
        role=UserRole.ADMIN,
    ),
    SeedUserSpec(
        email="serwisant@helpdesk.local",
        full_name="Piotr Nowak (Serwisant)",
        password="Serwis123!",
        role=UserRole.TECHNICIAN,
    ),
    SeedUserSpec(
        email="jan.kowalski@helpdesk.local",
        full_name="Jan Kowalski",
        password="User123!",
        role=UserRole.REPORTER,
    ),
)

SEED_CATEGORIES: tuple[SeedCategorySpec, ...] = (
    SeedCategorySpec(
        name="Sieć i VPN",
        description="Problemy z Wi-Fi, LAN, dostępem zdalnym VPN oraz połączeniem z internetem.",
    ),
    SeedCategorySpec(
        name="Sprzęt i drukarki",
        description="Awarie laptopów, monitorów, stacji dokujących, drukarek i akcesoriów.",
    ),
    SeedCategorySpec(
        name="Oprogramowanie i poczta",
        description="Błędy aplikacji biurowych, poczty e-mail, przeglądarek oraz systemu operacyjnego.",
    ),
    SeedCategorySpec(
        name="Konta i dostępy",
        description="Reset haseł, blokady kont AD/SSO, uwierzytelnianie MFA i uprawnienia.",
    ),
    SeedCategorySpec(
        name="Inne",
        description="Pozostałe zgłoszenia IT oraz domyślna kategoria w trybie awaryjnym WNF-02.",
    ),
)


def seed_base_data() -> None:
    """Create tables if missing and insert demo accounts and IT categories idempotently."""
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        user_repo = UserRepository(db)
        category_repo = CategoryRepository(db)
        admin_service = AdminService(user_repo=user_repo, category_repo=category_repo)

        created_users = 0
        for spec in SEED_USERS:
            if user_repo.get_by_email(spec.email) is None:
                admin_service.create_user(
                    email=spec.email,
                    full_name=spec.full_name,
                    password=spec.password,
                    role=spec.role,
                )
                created_users += 1

        created_categories = 0
        for spec in SEED_CATEGORIES:
            if category_repo.get_by_name(spec.name) is None:
                admin_service.create_category(
                    name=spec.name,
                    description=spec.description,
                )
                created_categories += 1

        print(
            f"[seed] Profile={settings.ai_provider} | Dim={settings.embedding_dim} | "
            f"Users created={created_users}/{len(SEED_USERS)} | "
            f"Categories created={created_categories}/{len(SEED_CATEGORIES)}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    seed_base_data()
