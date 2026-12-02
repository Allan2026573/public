"""
SQLAlchemy database models and setup for NextGen ATLAS AI.
"""
import json
from datetime import datetime
from enum import Enum as PyEnum
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
    sessionmaker,
)
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class MissionTrack(PyEnum):
    MEDICAL_HEALTHCARE_AI = "medical_healthcare_ai"
    BROAD_AI_DATA_ANNOTATION = "broad_ai_data_annotation"
    CROSS_INDUSTRY_STAFFING_TECH = "cross_industry_staffing_tech"


class MissionStatus(PyEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    LIVE_RESEARCH_FAILED = "live_research_failed"


class OrganizationStage(PyEnum):
    DISCOVERED = "discovered"
    QUALIFIED = "qualified"
    DRAFT_READY = "draft_ready"
    APPROVED_SENT = "approved_sent"
    REPLIED = "replied"
    MEETING = "meeting"
    PROPOSAL = "proposal"
    WON = "won"
    ARCHIVED = "archived"


class EpistemicCategory(PyEnum):
    VERIFIED_FACT = "verified_fact"
    EVIDENCE_BASED_INTERPRETATION = "evidence_based_interpretation"
    POTENTIAL_OPPORTUNITY = "potential_opportunity"
    UNCONFIRMED_ASSUMPTION = "unconfirmed_assumption"
    RECOMMENDATION = "recommendation"


class ContactType(PyEnum):
    CORPORATE_GENERIC = "corporate_generic"
    DECISION_MAKER_PUBLIC = "decision_maker_public"


class OutreachChannel(PyEnum):
    EMAIL = "email"
    LINKEDIN = "linkedin"


class ApprovalStatus(PyEnum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    SENT = "sent"


class FollowUpStatus(PyEnum):
    PENDING = "pending"
    APPROVED = "approved"
    COMPLETED = "completed"
    DISMISSED = "dismissed"


class ActorType(PyEnum):
    ATLAS_AGENT = "ATLAS_AGENT"
    FOUNDER = "FOUNDER"


class AutonomyMode(PyEnum):
    DRAFT_ONLY_APPROVAL_REQUIRED = "DRAFT_ONLY_APPROVAL_REQUIRED"


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    autonomy_mode: Mapped[AutonomyMode] = mapped_column(
        Enum(AutonomyMode), default=AutonomyMode.DRAFT_ONLY_APPROVAL_REQUIRED
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    missions: Mapped[list["Mission"]] = relationship(back_populates="workspace")
    organizations: Mapped[list["Organization"]] = relationship(back_populates="workspace")
    audit_logs: Mapped[list["AuditLog"]] = relationship(back_populates="workspace")


class Mission(Base):
    __tablename__ = "missions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(64), ForeignKey("workspaces.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    mission_track: Mapped[MissionTrack] = mapped_column(Enum(MissionTrack, values_callable=lambda x: [e.value for e in x]))
    target_geographies: Mapped[list[str]] = mapped_column(JSON, default=list)
    search_queries: Mapped[list[str]] = mapped_column(JSON, default=list)
    max_organizations: Mapped[int] = mapped_column(Integer, default=10)
    status: Mapped[MissionStatus] = mapped_column(Enum(MissionStatus, values_callable=lambda x: [e.value for e in x]), default=MissionStatus.QUEUED)
    progress_step: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="missions")
    organizations: Mapped[list["Organization"]] = relationship(back_populates="mission")


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(64), ForeignKey("workspaces.id"), index=True)
    mission_id: Mapped[str] = mapped_column(String(64), ForeignKey("missions.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    website_url: Mapped[str] = mapped_column(String(500))
    domain: Mapped[str] = mapped_column(String(255), index=True)
    industry_track: Mapped[MissionTrack] = mapped_column(Enum(MissionTrack, values_callable=lambda x: [e.value for e in x]))
    country: Mapped[str] = mapped_column(String(100))
    description_verified: Mapped[str] = mapped_column(Text)
    hiring_signals_summary: Mapped[str] = mapped_column(Text)
    outsourced_fit_reasoning: Mapped[str] = mapped_column(Text)
    lead_score: Mapped[int] = mapped_column(Integer, default=0)
    score_breakdown: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)
    recommended_nextgen_division: Mapped[str] = mapped_column(String(255))
    stage: Mapped[OrganizationStage] = mapped_column(Enum(OrganizationStage, values_callable=lambda x: [e.value for e in x]), default=OrganizationStage.DISCOVERED)
    is_sample_data: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    workspace: Mapped["Workspace"] = relationship(back_populates="organizations")
    mission: Mapped["Mission"] = relationship(back_populates="organizations")
    evidence_items: Mapped[list["EvidenceItem"]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    contacts: Mapped[list["Contact"]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    opportunities: Mapped[list["Opportunity"]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    outreach_drafts: Mapped[list["OutreachDraft"]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    follow_ups: Mapped[list["FollowUp"]] = relationship(back_populates="organization", cascade="all, delete-orphan")


class EvidenceItem(Base):
    __tablename__ = "evidence_items"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), ForeignKey("organizations.id"), index=True)
    epistemic_category: Mapped[EpistemicCategory] = mapped_column(Enum(EpistemicCategory, values_callable=lambda x: [e.value for e in x]))
    claim_text: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(String(500))
    raw_excerpt: Mapped[str] = mapped_column(Text)
    retrieved_at_utc: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    organization: Mapped["Organization"] = relationship(back_populates="evidence_items")


class Contact(Base):
    __tablename__ = "contacts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), ForeignKey("organizations.id"), index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    role_title: Mapped[str] = mapped_column(String(255))
    email_or_profile_url: Mapped[str] = mapped_column(String(500))
    contact_type: Mapped[ContactType] = mapped_column(Enum(ContactType, values_callable=lambda x: [e.value for e in x]))
    source_url: Mapped[str] = mapped_column(String(500))
    compliance_note: Mapped[str] = mapped_column(Text)
    verified_at_utc: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    organization: Mapped["Organization"] = relationship(back_populates="contacts")


class Opportunity(Base):
    __tablename__ = "opportunities"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), ForeignKey("organizations.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    matched_offering: Mapped[str] = mapped_column(String(255))
    estimated_seats: Mapped[int] = mapped_column(Integer, default=1)
    estimated_monthly_value_usd: Mapped[float] = mapped_column(default=0.0)
    next_logical_step: Mapped[str] = mapped_column(Text)
    obstacles: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(50), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    organization: Mapped["Organization"] = relationship(back_populates="opportunities")
    outreach_drafts: Mapped[list["OutreachDraft"]] = relationship(back_populates="opportunity", cascade="all, delete-orphan")


class OutreachDraft(Base):
    __tablename__ = "outreach_drafts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), ForeignKey("organizations.id"), index=True)
    opportunity_id: Mapped[str] = mapped_column(String(64), ForeignKey("opportunities.id"), index=True)
    channel: Mapped[OutreachChannel] = mapped_column(Enum(OutreachChannel, values_callable=lambda x: [e.value for e in x]))
    recipient_label: Mapped[str] = mapped_column(String(255))
    subject_line: Mapped[str] = mapped_column(String(500))
    body_text: Mapped[str] = mapped_column(Text)
    compliance_footer: Mapped[str] = mapped_column(Text)
    approval_status: Mapped[ApprovalStatus] = mapped_column(Enum(ApprovalStatus, values_callable=lambda x: [e.value for e in x]), default=ApprovalStatus.PENDING_APPROVAL)
    reviewer_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    organization: Mapped["Organization"] = relationship(back_populates="outreach_drafts")
    opportunity: Mapped["Opportunity"] = relationship(back_populates="outreach_drafts")
    follow_ups: Mapped[list["FollowUp"]] = relationship(back_populates="outreach_draft", cascade="all, delete-orphan")


class FollowUp(Base):
    __tablename__ = "follow_ups"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), ForeignKey("organizations.id"), index=True)
    outreach_draft_id: Mapped[str] = mapped_column(String(64), ForeignKey("outreach_drafts.id"), index=True)
    due_date: Mapped[datetime] = mapped_column(DateTime)
    recommended_strategy: Mapped[str] = mapped_column(Text)
    draft_followup_text: Mapped[str] = mapped_column(Text)
    status: Mapped[FollowUpStatus] = mapped_column(Enum(FollowUpStatus, values_callable=lambda x: [e.value for e in x]), default=FollowUpStatus.PENDING)

    organization: Mapped["Organization"] = relationship(back_populates="follow_ups")
    outreach_draft: Mapped["OutreachDraft"] = relationship(back_populates="follow_ups")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(64), ForeignKey("workspaces.id"), index=True)
    actor: Mapped[ActorType] = mapped_column(Enum(ActorType, values_callable=lambda x: [e.value for e in x]))
    action_type: Mapped[str] = mapped_column(String(100))
    entity_type: Mapped[str] = mapped_column(String(100))
    entity_id: Mapped[str] = mapped_column(String(64), index=True)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    workspace: Mapped["Workspace"] = relationship(back_populates="audit_logs")


class Settings(Base):
    __tablename__ = "settings"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default="global")
    gemini_api_key: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    tavily_api_key: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    smtp_host: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    smtp_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    smtp_username: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    smtp_password: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    smtp_from_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    live_research_mode: Mapped[bool] = mapped_column(default=True)
    seat_tracker_current: Mapped[int] = mapped_column(Integer, default=1)
    seat_tracker_target: Mapped[int] = mapped_column(Integer, default=10)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# Database setup
DATABASE_URL = "sqlite:///./data/atlas.db"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db() -> None:
    """Initialize database tables."""
    Base.metadata.create_all(bind=engine)

    # Seed default workspace and settings
    db = SessionLocal()
    try:
        # Check if workspace exists
        workspace = db.query(Workspace).filter(Workspace.slug == "nextgen-healthtech-academy").first()
        if not workspace:
            workspace = Workspace(
                id="nextgen-healthtech-academy",
                name="NextGen HealthTech Academy",
                slug="nextgen-healthtech-academy",
                autonomy_mode=AutonomyMode.DRAFT_ONLY_APPROVAL_REQUIRED,
            )
            db.add(workspace)

        # Check if settings exist
        settings = db.query(Settings).filter(Settings.id == "global").first()
        if not settings:
            settings = Settings(id="global")
            db.add(settings)

        db.commit()
    finally:
        db.close()


def get_db():
    """Dependency for FastAPI to get DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Enable foreign keys for SQLite
@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()