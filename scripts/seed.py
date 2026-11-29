"""Idempotent seed script for the active database profile (.env).

Populates:
- 3 test accounts (Admin, Technician, Reporter)
- 5 IT categories (including the default fallback category "Inne")
- 12 closed historical tickets indexed in pgvector RAG with embeddings generated
  by the active AIProvider (Ollama 768 dims or OpenAI 1536 dims).

Run with: ``python -m scripts.seed``
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import Base, SessionLocal, engine
import app.models  # noqa: F401 - register ORM models before create_all
from app.models.enums import TicketPriority, TicketStatus, UserRole
from app.models.ticket import Ticket
from app.repositories import CategoryRepository, TicketRepository, UserRepository
from app.services import AdminService
from app.services.ai import AIProvider, AIProviderError, create_ai_provider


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


@dataclass(frozen=True)
class SeedTicketSpec:
    """Declarative specification of a closed historical ticket for the RAG knowledge base."""

    title: str
    description: str
    category_name: str
    priority: TicketPriority
    final_resolution: str
    days_ago: int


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
        description="Pozostałe zgłoszenia IT oraz domyślna kategoria w trybie awaryjnym.",
    ),
)

SEED_RAG_TICKETS: tuple[SeedTicketSpec, ...] = (
    SeedTicketSpec(
        title="VPN Cisco AnyConnect rozłącza się po 5 sekundach z błędem certyfikatu",
        description=(
            "Podczas łączenia się z firmowym VPN z domu klient Cisco AnyConnect łączy się, "
            "a po kilku sekundach zrywa połączenie z komunikatem o nieprawidłowym certyfikacie "
            "lub przekroczeniu czasu sesji."
        ),
        category_name="Sieć i VPN",
        priority=TicketPriority.HIGH,
        final_resolution=(
            "1. Zamknij całkowicie Cisco AnyConnect (również z zasobnika systemowego).\n"
            "2. Otwórz Ustawienia klienta i wyczyść pamięć podręczną profilu połączenia.\n"
            "3. Zaloguj się ponownie przez bramkę SSO (vpn.firma.local) i zaakceptuj odświeżony certyfikat.\n"
            "4. Jeśli problem utrzymuje się na sieci LTE/domowej, przełącz transport na TLS w preferencjach klienta."
        ),
        days_ago=30,
    ),
    SeedTicketSpec(
        title="Brak internetu w sieci firmowej Wi-Fi na laptopie z Windows 11",
        description=(
            "Laptop widzi sieć firmową Wi-Fi, ale po kliknięciu Połącz pokazuje komunikat "
            "'Nie można połączyć się z tą siecią' albo łączy się z komunikatem 'Brak internetu'."
        ),
        category_name="Sieć i VPN",
        priority=TicketPriority.MEDIUM,
        final_resolution=(
            "1. W Ustawieniach Windows -> Sieć i internet -> Wi-Fi -> Zarządzaj znanymi sieciami kliknij 'Zapomnij' przy sieci firmowej.\n"
            "2. Otwórz Menedżer poświadczeń systemu Windows i usuń stare poświadczenia sieciowe.\n"
            "3. Połącz się ponownie z siecią Wi-Fi używając aktualnego loginu domenowego i hasła oraz zaakceptuj certyfikat RADIUS."
        ),
        days_ago=27,
    ),
    SeedTicketSpec(
        title="Brak dostępu do dysków sieciowych SMB podczas pracy zdalnej",
        description=(
            "Po połączeniu z VPN nie otwierają się zmapowane udziały sieciowe Z: i S:. "
            "Eksplorator Windows zgłasza błąd 'Nazwa sieciowa nie jest już dostępna'."
        ),
        category_name="Sieć i VPN",
        priority=TicketPriority.HIGH,
        final_resolution=(
            "1. Upewnij się, że w kliencie VPN wybrano profil 'Corporate Full-Tunnel'.\n"
            "2. Otwórz wiersz poleceń (cmd) i wykonaj: ipconfig /flushdns.\n"
            "3. W Eksploratorze Windows wpisz pełną ścieżkę FQDN (np. \\\\fileserver.firma.local\\udzial) "
            "i zmapuj dysk ponownie z zaznaczoną opcją 'Połącz używając innych poświadczeń'."
        ),
        days_ago=25,
    ),
    SeedTicketSpec(
        title="Drukarka sieciowa HP w pokoju 204 nie drukuje — kolejka zablokowana",
        description=(
            "Dokumenty wysłane na drukarkę sieciową HP LaserJet stoją ze statusem 'Drukowanie' "
            "lub 'Usuwanie' i żadne nowe zadania nie wychodzą."
        ),
        category_name="Sprzęt i drukarki",
        priority=TicketPriority.MEDIUM,
        final_resolution=(
            "1. Anuluj wszystkie zablokowane zadania w kolejce drukowania.\n"
            "2. Zrestartuj usługę Bufor wydruku (Print Spooler) w services.msc lub przez 'net stop spooler && net start spooler'.\n"
            "3. Jeśli kolejka nadal wisi, usuń pliki tymczasowe z folderu C:\\Windows\\System32\\spool\\PRINTERS i ponów wydruk."
        ),
        days_ago=22,
    ),
    SeedTicketSpec(
        title="Drugi monitor podłączony przez stację dokującą USB-C miga lub nie ma sygnału",
        description=(
            "Po podpięciu laptopa do stacji dokującej USB-C zewnętrzny monitor raz na kilka minut "
            "gaśnie na 2 sekundy albo w ogóle nie wykrywa sygnału DisplayPort/HDMI."
        ),
        category_name="Sprzęt i drukarki",
        priority=TicketPriority.MEDIUM,
        final_resolution=(
            "1. Odłącz stację dokującą od laptopa oraz wyjmij jej kabel zasilający z gniazdka na 30 sekund (pełny power-cycle).\n"
            "2. Podłącz zasilanie stacji, a dopiero potem kabel USB-C do portu Thunderbolt w laptopie.\n"
            "3. Zainstaluj aktualny sterownik graficzny oraz sterownik DisplayLink z Centrum Oprogramowania."
        ),
        days_ago=20,
    ),
    SeedTicketSpec(
        title="Laptop nie ładuje baterii przez port USB-C — komunikat o słabej ładowarce",
        description=(
            "Po podłączeniu zasilacza ikona baterii nie pokazuje ładowania lub pojawia się "
            "ostrzeżenie o zbyt niskiej mocy ładowania, a bateria spada podczas pracy."
        ),
        category_name="Sprzęt i drukarki",
        priority=TicketPriority.HIGH,
        final_resolution=(
            "1. Sprawdź, czy używasz oryginalnego zasilacza min. 65W podpiętego do portu USB-C z ikoną ładowania/Thunderbolt.\n"
            "2. Odłącz zasilacz oraz wszystkie urządzenia USB, wyłącz laptopa i przytrzymaj przycisk zasilania przez 15 sekund (reset kontrolera EC).\n"
            "3. Podłącz zasilacz bezpośrednio do gniazdka (z pominięciem stacji dokującej) i uruchom ponownie komputer."
        ),
        days_ago=18,
    ),
    SeedTicketSpec(
        title="Microsoft Outlook zawiesza się na ekranie ładowania profilu",
        description=(
            "Po kliknięciu ikony Outlook pojawia się niebieskie okno 'Ładowanie profilu' i aplikacja "
            "nie odpowiada, przez co nie można odebrać poczty firmowej."
        ),
        category_name="Oprogramowanie i poczta",
        priority=TicketPriority.MEDIUM,
        final_resolution=(
            "1. Zamknij wszystkie procesy OUTLOOK.EXE w Menedżerze zadań.\n"
            "2. Uruchom Outlook w trybie awaryjnym: Win+R -> wpisz 'outlook.exe /safe'.\n"
            "3. Wyłącz zbędne dodatki COM (Plik -> Opcje -> Dodatki -> Dodatki COM).\n"
            "4. Jeśli problem wraca, zmień nazwę pliku .ost w %LOCALAPPDATA%\\Microsoft\\Outlook, aby Outlook odbudował lokalną kopię skrzynki."
        ),
        days_ago=16,
    ),
    SeedTicketSpec(
        title="Microsoft Teams nie wykrywa mikrofonu podczas spotkań online",
        description=(
            "Uczestnicy spotkania na Microsoft Teams mnie nie słyszą. Słuchawki działają, "
            "ale na liście urządzeń mikrofon nie reaguje na głos."
        ),
        category_name="Oprogramowanie i poczta",
        priority=TicketPriority.MEDIUM,
        final_resolution=(
            "1. W Ustawieniach Windows -> Prywatność i zabezpieczenia -> Mikrofon upewnij się, że dostęp dla aplikacji klasycznych jest włączony.\n"
            "2. W Microsoft Teams -> Ustawienia -> Urządzenia wybierz ręcznie właściwy mikrofon zestawu słuchawkowego i wykonaj połączenie testowe.\n"
            "3. Jeśli urządzenie nadal nie działa, zamknij Teams całkowicie, usuń cache z %LOCALAPPDATA%\\Packages\\MSTeams_8wekyb3d8bbwe i uruchom ponownie."
        ),
        days_ago=14,
    ),
    SeedTicketSpec(
        title="Pliki PDF otwierają się w przeglądarce Edge zamiast Adobe Acrobat Reader",
        description=(
            "Po aktualizacji systemu Windows wszystkie załączniki i dokumenty PDF automatycznie "
            "otwierają się w Microsoft Edge, gdzie brakuje funkcji podpisu kwalifikowanego."
        ),
        category_name="Oprogramowanie i poczta",
        priority=TicketPriority.LOW,
        final_resolution=(
            "1. Kliknij prawym przyciskiem myszy na dowolny plik PDF -> Właściwości.\n"
            "2. W polu 'Otwierane za pomocą' kliknij przycisk 'Zmień', wybierz Adobe Acrobat Reader i zatwierdź przyciskiem 'Ustaw jako domyślną'.\n"
            "3. Zatwierdź zmianę przyciskiem Zastosuj i OK."
        ),
        days_ago=12,
    ),
    SeedTicketSpec(
        title="Konto domenowe Active Directory zablokowane po zmianie hasła",
        description=(
            "Po wczorajszej zmianie hasła firmowego konto co kilkanaście minut ponownie się blokuje "
            "i nie mogę zalogować się do Windows ani poczty."
        ),
        category_name="Konta i dostępy",
        priority=TicketPriority.CRITICAL,
        final_resolution=(
            "1. Zaktualizuj hasło na telefonie służbowym (klient poczty, Teams oraz sieć Wi-Fi), ponieważ stare hasło wielokrotnie blokuje konto.\n"
            "2. W Menedżerze poświadczeń systemu Windows usuń wszystkie zapisane poświadczenia zawierające stare hasło.\n"
            "3. Zgłoś odblokowanie konta w Active Directory (serwisant zdejmuje blokadę) i zaloguj się ponownie nowym hasłem."
        ),
        days_ago=9,
    ),
    SeedTicketSpec(
        title="Microsoft Authenticator nie generuje kodów MFA po zmianie telefonu",
        description=(
            "Kupiłem nowy telefon i przeniosłem aplikacje, ale Microsoft Authenticator nie wyświetla "
            "kodów jednorazowych do logowania SSO / Office 365."
        ),
        category_name="Konta i dostępy",
        priority=TicketPriority.HIGH,
        final_resolution=(
            "1. Sprawdź, czy na ekranie logowania możesz wybrać alternatywną metodę weryfikacji (SMS lub połączenie głosowe).\n"
            "2. Jeśli brak metody zapasowej, administrator IT wykonuje akcję 'Require re-register multifactor authentication' w Entra ID.\n"
            "3. Zaloguj się na aka.ms/mfasetup i zeskanuj nowy kod QR w aplikacji Microsoft Authenticator na nowym telefonie."
        ),
        days_ago=6,
    ),
    SeedTicketSpec(
        title="Prośba o instalację narzędzi deweloperskich VS Code, Git i Docker Desktop",
        description=(
            "Nowy pracownik działu IT potrzebuje uprawnień i instalacji środowiska programistycznego "
            "(Visual Studio Code, Git oraz Docker Desktop) na służbowym laptopie."
        ),
        category_name="Inne",
        priority=TicketPriority.LOW,
        final_resolution=(
            "1. Zainstaluj zatwierdzone pakiety Visual Studio Code oraz Git z firmowego Centrum Oprogramowania (nie wymaga uprawnień admina).\n"
            "2. Dla Docker Desktop serwisant wykonuje instalację z konta administracyjnego, włącza WSL2 i dodaje konto użytkownika do grupy lokalnej 'docker-users'.\n"
            "3. Po dodaniu do grupy wyloguj się i zaloguj ponownie w Windows."
        ),
        days_ago=3,
    ),
)


def _find_ticket_by_title(db: Session, title: str) -> Ticket | None:
    stmt = select(Ticket).where(Ticket.title == title)
    return db.scalar(stmt)


def _try_generate_embedding(provider: AIProvider | None, title: str, description: str) -> list[float] | None:
    if provider is None:
        return None
    text = f"{title.strip()}\n{description.strip()}"
    try:
        return provider.generate_embedding(text)
    except AIProviderError as exc:
        print(f"[seed] Warning: embedding failed for {title!r}: {exc}")
        return None


def seed_database() -> None:
    """Create tables if missing and idempotently seed users, categories, and 12 RAG tickets."""
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        user_repo = UserRepository(db)
        category_repo = CategoryRepository(db)
        ticket_repo = TicketRepository(db)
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

        reporter = user_repo.get_by_email("jan.kowalski@helpdesk.local")
        technician = user_repo.get_by_email("serwisant@helpdesk.local")
        if reporter is None or technician is None:
            raise RuntimeError("Required seed accounts were not found after user seeding.")

        ai_provider = create_ai_provider(settings)
        if ai_provider is None:
            print("[seed] AI_PROVIDER=disabled -> historical tickets will be saved without vectors.")

        created_tickets = 0
        embedded_tickets = 0
        now = datetime.now(timezone.utc)

        for spec in SEED_RAG_TICKETS:
            existing = _find_ticket_by_title(db, spec.title)
            if existing is not None:
                # Backfill missing vectors if the previous run executed while AI was offline.
                if existing.embedding is None and ai_provider is not None:
                    vector = _try_generate_embedding(ai_provider, existing.title, existing.description)
                    if vector is not None:
                        existing.embedding = vector
                        existing.is_indexed_in_rag = True
                        ticket_repo.update(existing)
                        embedded_tickets += 1
                continue

            category = category_repo.get_by_name(spec.category_name)
            vector = _try_generate_embedding(ai_provider, spec.title, spec.description)
            is_indexed = vector is not None
            if is_indexed:
                embedded_tickets += 1

            resolved_at = now - timedelta(days=spec.days_ago)
            ticket = Ticket(
                title=spec.title,
                description=spec.description,
                status=TicketStatus.CLOSED,
                priority=spec.priority,
                ai_suggested_solution=None,
                ai_fallback_used=False,
                final_resolution=spec.final_resolution,
                is_indexed_in_rag=is_indexed,
                embedding=vector,
                created_at=resolved_at - timedelta(hours=3),
                resolved_at=resolved_at,
                author_id=reporter.id,
                assigned_to_id=technician.id,
                category_id=category.id if category else None,
            )
            ticket_repo.create(ticket)
            created_tickets += 1

        print(
            f"[seed] Profile={settings.ai_provider} | Dim={settings.embedding_dim} | "
            f"Users created={created_users}/{len(SEED_USERS)} | "
            f"Categories created={created_categories}/{len(SEED_CATEGORIES)} | "
            f"RAG tickets created={created_tickets}/{len(SEED_RAG_TICKETS)} | "
            f"Embeddings generated={embedded_tickets}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    seed_database()
