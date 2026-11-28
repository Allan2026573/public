"""
NextGen ATLAS AI - FastAPI Main Application.
"""
import os
import uuid
import shutil
from datetime import datetime, timezone, timedelta
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Depends, HTTPException, BackgroundTasks, Request, Form
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import (
    init_db, get_db, SessionLocal,
    Workspace, Mission, Organization, EvidenceItem, Contact,
    Opportunity, OutreachDraft, FollowUp, AuditLog, Settings,
    MissionStatus, OrganizationStage, ApprovalStatus, FollowUpStatus,
    ActorType, MissionTrack, EpistemicCategory,
)
from models import (
    MissionCreate, MissionResponse, OrganizationResponse, EvidenceItemResponse,
    ContactResponse, OpportunityResponse, OutreachDraftResponse, FollowUpResponse,
    AuditLogResponse, SettingsUpdate, SettingsResponse, KPIResponse, ReportResponse,
    SeatTrackerUpdate,
)
from services.agent_engine import run_mission_background
from services.search_tool import create_search_tool
from prompts.identity import EPISTEMIC_CATEGORY_CONFIG, NEXTGEN_DIVISIONS


# Load environment variables
def load_env():
    env_path = "/workspace/app/.env"
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ[key.strip()] = value.strip()


load_env()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    init_db()
    print("ATLAS AI initialized. Database ready at ./data/atlas.db")
    yield
    # Shutdown
    print("ATLAS AI shutting down...")


app = FastAPI(
    title="NextGen ATLAS AI",
    description="Automated Talent Acquisition and Lead Advancement System",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS - restrict to localhost for local deployment safety
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8000", "http://127.0.0.1:8000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static files
app.mount("/static", StaticFiles(directory="/workspace/app/static"), name="static")


# Dependency to get settings
def get_settings(db: Session = Depends(get_db)) -> Settings:
    settings = db.query(Settings).filter(Settings.id == "global").first()
    if not settings:
        settings = Settings(id="global")
        db.add(settings)
        db.commit()
        db.refresh(settings)
    return settings


def get_workspace(db: Session = Depends(get_db)) -> Workspace:
    workspace = db.query(Workspace).filter(Workspace.slug == "nextgen-healthtech-academy").first()
    if not workspace:
        raise HTTPException(404, "Workspace not found")
    return workspace


# ============================================================
# ROOT - Serve Mission Control UI
# ============================================================
@app.get("/", response_class=HTMLResponse)
async def root():
    return FileResponse("/workspace/app/static/index.html")


# ============================================================
# SETTINGS ENDPOINTS
# ============================================================
def _mask_secret(value: Optional[str]) -> Optional[str]:
    """Return masked version of secret for safe display."""
    if not value:
        return None
    if len(value) <= 8:
        return "••••••••"
    return value[:4] + "••••••••" + value[-4:]


@app.get("/api/settings", response_model=SettingsResponse)
async def get_settings_api(settings: Settings = Depends(get_settings)):
    return SettingsResponse(
        gemini_api_key=_mask_secret(settings.gemini_api_key),
        tavily_api_key=_mask_secret(settings.tavily_api_key),
        smtp_host=settings.smtp_host,
        smtp_port=settings.smtp_port,
        smtp_username=settings.smtp_username,
        smtp_password=_mask_secret(settings.smtp_password),
        smtp_from_email=settings.smtp_from_email,
        live_research_mode=settings.live_research_mode,
    )


@app.post("/api/settings", response_model=SettingsResponse)
async def update_settings(
    update: SettingsUpdate,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    if update.gemini_api_key is not None:
        settings.gemini_api_key = update.gemini_api_key
    if update.tavily_api_key is not None:
        settings.tavily_api_key = update.tavily_api_key
    if update.smtp_host is not None:
        settings.smtp_host = update.smtp_host
    if update.smtp_port is not None:
        settings.smtp_port = update.smtp_port
    if update.smtp_username is not None:
        settings.smtp_username = update.smtp_username
    if update.smtp_password is not None:
        settings.smtp_password = update.smtp_password
    if update.smtp_from_email is not None:
        settings.smtp_from_email = update.smtp_from_email
    if update.live_research_mode is not None:
        settings.live_research_mode = update.live_research_mode
    
    settings.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(settings)
    
    # Log audit
    audit = AuditLog(
        id=str(uuid.uuid4())[:8],
        workspace_id="nextgen-healthtech-academy",
        actor=ActorType.FOUNDER,
        action_type="settings_updated",
        entity_type="settings",
        entity_id="global",
        details_json={"fields_updated": [k for k, v in update.model_dump().items() if v is not None]},
    )
    db.add(audit)
    db.commit()
    
    return SettingsResponse(
        gemini_api_key=_mask_secret(settings.gemini_api_key),
        tavily_api_key=_mask_secret(settings.tavily_api_key),
        smtp_host=settings.smtp_host,
        smtp_port=settings.smtp_port,
        smtp_username=settings.smtp_username,
        smtp_password=_mask_secret(settings.smtp_password),
        smtp_from_email=settings.smtp_from_email,
        live_research_mode=settings.live_research_mode,
    )


@app.get("/api/settings/backup")
async def download_backup():
    """Download database backup."""
    backup_path = f"/workspace/app/data/atlas_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    shutil.copy2("/workspace/app/data/atlas.db", backup_path)
    return FileResponse(backup_path, filename=f"atlas_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db")


# ============================================================
# KPI ENDPOINTS
# ============================================================
@app.get("/api/kpi", response_model=KPIResponse)
async def get_kpi(db: Session = Depends(get_db), workspace: Workspace = Depends(get_workspace)):
    qualified = db.query(Organization).filter(
        Organization.workspace_id == workspace.id,
        Organization.stage.in_([OrganizationStage.QUALIFIED, OrganizationStage.DRAFT_READY])
    ).count()
    
    pending = db.query(OutreachDraft).join(Organization).filter(
        Organization.workspace_id == workspace.id,
        OutreachDraft.approval_status == ApprovalStatus.PENDING_APPROVAL
    ).count()
    
    active = db.query(Organization).filter(
        Organization.workspace_id == workspace.id,
        Organization.stage.in_([OrganizationStage.APPROVED_SENT, OrganizationStage.REPLIED, OrganizationStage.MEETING, OrganizationStage.PROPOSAL])
    ).count()
    
    settings = db.query(Settings).filter(Settings.id == "global").first()
    seat_current = settings.seat_tracker_current if settings else 1
    seat_target = settings.seat_tracker_target if settings else 10
    
    return KPIResponse(
        qualified_opportunities=qualified,
        pending_approvals=pending,
        active_conversations=active,
        seat_tracker_current=seat_current,
        seat_tracker_target=seat_target,
    )


@app.post("/api/kpi/seat-tracker")
async def update_seat_tracker(update: SeatTrackerUpdate, db: Session = Depends(get_db)):
    settings = db.query(Settings).filter(Settings.id == "global").first()
    if not settings:
        settings = Settings(id="global")
        db.add(settings)
    settings.seat_tracker_current = max(1, min(update.current, settings.seat_tracker_target))
    db.commit()
    return {"current": settings.seat_tracker_current, "target": settings.seat_tracker_target}


# ============================================================
# MISSION ENDPOINTS
# ============================================================
@app.get("/api/missions", response_model=list[MissionResponse])
async def list_missions(db: Session = Depends(get_db), workspace: Workspace = Depends(get_workspace)):
    missions = db.query(Mission).filter(Mission.workspace_id == workspace.id).order_by(Mission.created_at.desc()).all()
    return [MissionResponse.model_validate(m) for m in missions]


@app.post("/api/missions", response_model=MissionResponse)
async def create_mission(
    mission_data: MissionCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_workspace),
    settings: Settings = Depends(get_settings),
):
    mission_id = str(uuid.uuid4())[:8]
    mission = Mission(
        id=mission_id,
        workspace_id=workspace.id,
        title=mission_data.title,
        mission_track=mission_data.mission_track,
        target_geographies=mission_data.target_geographies,
        search_queries=mission_data.search_queries,
        max_organizations=mission_data.max_organizations,
        status=MissionStatus.QUEUED,
        progress_step=0,
    )
    db.add(mission)
    db.commit()
    
    # Log audit
    audit = AuditLog(
        id=str(uuid.uuid4())[:8],
        workspace_id=workspace.id,
        actor=ActorType.FOUNDER,
        action_type="mission_created",
        entity_type="mission",
        entity_id=mission.id,
        details_json=mission_data.model_dump(),
    )
    db.add(audit)
    db.commit()
    
    # Start background execution
    background_tasks.add_task(
        run_mission_background,
        mission.id,
        SessionLocal,
        settings.gemini_api_key or "",
        settings.tavily_api_key or "",
        settings.live_research_mode,
    )
    
    return MissionResponse.model_validate(mission)


@app.get("/api/missions/{mission_id}", response_model=MissionResponse)
async def get_mission(mission_id: str, db: Session = Depends(get_db), workspace: Workspace = Depends(get_workspace)):
    mission = db.query(Mission).filter(Mission.id == mission_id, Mission.workspace_id == workspace.id).first()
    if not mission:
        raise HTTPException(404, "Mission not found")
    return MissionResponse.model_validate(mission)


@app.get("/api/missions/{mission_id}/progress")
async def get_mission_progress(mission_id: str, db: Session = Depends(get_db), workspace: Workspace = Depends(get_workspace)):
    mission = db.query(Mission).filter(Mission.id == mission_id, Mission.workspace_id == workspace.id).first()
    if not mission:
        raise HTTPException(404, "Mission not found")
    return {
        "status": mission.status.value,
        "progress_step": mission.progress_step,
        "error_message": mission.error_message,
    }


# ============================================================
# ORGANIZATION ENDPOINTS
# ============================================================
@app.get("/api/organizations", response_model=list[OrganizationResponse])
async def list_organizations(
    mission_id: Optional[str] = None,
    stage: Optional[str] = None,
    track: Optional[str] = None,
    min_score: Optional[int] = None,
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_workspace),
):
    query = db.query(Organization).filter(Organization.workspace_id == workspace.id)
    
    if mission_id:
        query = query.filter(Organization.mission_id == mission_id)
    if stage:
        query = query.filter(Organization.stage == OrganizationStage(stage))
    if track:
        query = query.filter(Organization.industry_track == MissionTrack(track))
    if min_score is not None:
        query = query.filter(Organization.lead_score >= min_score)
    
    orgs = query.order_by(Organization.lead_score.desc()).all()
    return [OrganizationResponse.model_validate(o) for o in orgs]


@app.get("/api/organizations/{org_id}", response_model=OrganizationResponse)
async def get_organization(org_id: str, db: Session = Depends(get_db), workspace: Workspace = Depends(get_workspace)):
    org = db.query(Organization).filter(Organization.id == org_id, Organization.workspace_id == workspace.id).first()
    if not org:
        raise HTTPException(404, "Organization not found")
    return OrganizationResponse.model_validate(org)


@app.get("/api/organizations/{org_id}/evidence", response_model=list[EvidenceItemResponse])
async def get_organization_evidence(org_id: str, db: Session = Depends(get_db), workspace: Workspace = Depends(get_workspace)):
    org = db.query(Organization).filter(Organization.id == org_id, Organization.workspace_id == workspace.id).first()
    if not org:
        raise HTTPException(404, "Organization not found")
    evidence = db.query(EvidenceItem).filter(EvidenceItem.organization_id == org_id).all()
    return [EvidenceItemResponse.model_validate(e) for e in evidence]


@app.get("/api/organizations/{org_id}/contacts", response_model=list[ContactResponse])
async def get_organization_contacts(org_id: str, db: Session = Depends(get_db), workspace: Workspace = Depends(get_workspace)):
    org = db.query(Organization).filter(Organization.id == org_id, Organization.workspace_id == workspace.id).first()
    if not org:
        raise HTTPException(404, "Organization not found")
    contacts = db.query(Contact).filter(Contact.organization_id == org_id).all()
    return [ContactResponse.model_validate(c) for c in contacts]


@app.post("/api/organizations/{org_id}/stage")
async def update_organization_stage(
    org_id: str,
    stage: str = Form(...),
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_workspace),
):
    org = db.query(Organization).filter(Organization.id == org_id, Organization.workspace_id == workspace.id).first()
    if not org:
        raise HTTPException(404, "Organization not found")
    
    old_stage = org.stage
    org.stage = OrganizationStage(stage)
    org.updated_at = datetime.now(timezone.utc)
    db.commit()
    
    # Log audit
    audit = AuditLog(
        id=str(uuid.uuid4())[:8],
        workspace_id=workspace.id,
        actor=ActorType.FOUNDER,
        action_type="stage_updated",
        entity_type="organization",
        entity_id=org.id,
        details_json={"old_stage": old_stage.value, "new_stage": stage},
    )
    db.add(audit)
    db.commit()
    
    return {"success": True, "stage": stage}


# ============================================================
# OUTREACH DRAFT ENDPOINTS
# ============================================================
@app.get("/api/outreach-drafts", response_model=list[OutreachDraftResponse])
async def list_outreach_drafts(
    status: Optional[str] = None,
    org_id: Optional[str] = None,
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_workspace),
):
    query = db.query(OutreachDraft).join(Organization).filter(Organization.workspace_id == workspace.id)
    
    if status:
        query = query.filter(OutreachDraft.approval_status == ApprovalStatus(status))
    if org_id:
        query = query.filter(OutreachDraft.organization_id == org_id)
    
    drafts = query.order_by(OutreachDraft.created_at.desc()).all()
    return [OutreachDraftResponse.model_validate(d) for d in drafts]


@app.get("/api/outreach-drafts/{draft_id}", response_model=OutreachDraftResponse)
async def get_outreach_draft(draft_id: str, db: Session = Depends(get_db), workspace: Workspace = Depends(get_workspace)):
    draft = db.query(OutreachDraft).join(Organization).filter(
        OutreachDraft.id == draft_id,
        Organization.workspace_id == workspace.id
    ).first()
    if not draft:
        raise HTTPException(404, "Draft not found")
    return OutreachDraftResponse.model_validate(draft)


@app.post("/api/outreach-drafts/{draft_id}/approve")
async def approve_draft(
    draft_id: str,
    reviewer_notes: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_workspace),
):
    draft = db.query(OutreachDraft).join(Organization).filter(
        OutreachDraft.id == draft_id,
        Organization.workspace_id == workspace.id
    ).first()
    if not draft:
        raise HTTPException(404, "Draft not found")
    
    draft.approval_status = ApprovalStatus.APPROVED
    draft.reviewer_notes = reviewer_notes
    draft.approved_at = datetime.now(timezone.utc)
    db.commit()
    
    # Update organization stage
    org = db.query(Organization).filter(Organization.id == draft.organization_id).first()
    if org and org.stage == OrganizationStage.DRAFT_READY:
        org.stage = OrganizationStage.APPROVED_SENT
        org.updated_at = datetime.now(timezone.utc)
    
    # Log audit
    audit = AuditLog(
        id=str(uuid.uuid4())[:8],
        workspace_id=workspace.id,
        actor=ActorType.FOUNDER,
        action_type="draft_approved",
        entity_type="outreach_draft",
        entity_id=draft.id,
        details_json={"channel": draft.channel.value, "reviewer_notes": reviewer_notes},
    )
    db.add(audit)
    db.commit()
    
    return {"success": True, "status": "approved"}


@app.post("/api/outreach-drafts/{draft_id}/reject")
async def reject_draft(
    draft_id: str,
    reviewer_notes: str = Form(...),
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_workspace),
):
    draft = db.query(OutreachDraft).join(Organization).filter(
        OutreachDraft.id == draft_id,
        Organization.workspace_id == workspace.id
    ).first()
    if not draft:
        raise HTTPException(404, "Draft not found")
    
    draft.approval_status = ApprovalStatus.REJECTED
    draft.reviewer_notes = reviewer_notes
    db.commit()
    
    # Log audit
    audit = AuditLog(
        id=str(uuid.uuid4())[:8],
        workspace_id=workspace.id,
        actor=ActorType.FOUNDER,
        action_type="draft_rejected",
        entity_type="outreach_draft",
        entity_id=draft.id,
        details_json={"channel": draft.channel.value, "reviewer_notes": reviewer_notes},
    )
    db.add(audit)
    db.commit()
    
    return {"success": True, "status": "rejected"}


@app.post("/api/outreach-drafts/{draft_id}/mark-sent")
async def mark_draft_sent(
    draft_id: str,
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_workspace),
):
    draft = db.query(OutreachDraft).join(Organization).filter(
        OutreachDraft.id == draft_id,
        Organization.workspace_id == workspace.id
    ).first()
    if not draft:
        raise HTTPException(404, "Draft not found")
    
    draft.approval_status = ApprovalStatus.SENT
    draft.sent_at = datetime.now(timezone.utc)
    db.commit()
    
    # Update organization stage
    org = db.query(Organization).filter(Organization.id == draft.organization_id).first()
    if org and org.stage == OrganizationStage.APPROVED_SENT:
        org.stage = OrganizationStage.REPLIED  # Actually sent, awaiting reply
        org.updated_at = datetime.now(timezone.utc)
    
    # Create follow-up
    followup = FollowUp(
        id=str(uuid.uuid4())[:8],
        organization_id=draft.organization_id,
        outreach_draft_id=draft.id,
        due_date=datetime.now(timezone.utc) + timedelta(days=7),
        recommended_strategy="Follow up if no response in 7 days",
        draft_followup_text="Following up on my previous message...",
        status=FollowUpStatus.PENDING,
    )
    db.add(followup)
    
    # Log audit
    audit = AuditLog(
        id=str(uuid.uuid4())[:8],
        workspace_id=workspace.id,
        actor=ActorType.FOUNDER,
        action_type="draft_marked_sent",
        entity_type="outreach_draft",
        entity_id=draft.id,
        details_json={"channel": draft.channel.value},
    )
    db.add(audit)
    db.commit()
    
    return {"success": True, "status": "sent"}


# ============================================================
# FOLLOW-UP ENDPOINTS
# ============================================================
@app.get("/api/follow-ups", response_model=list[FollowUpResponse])
async def list_follow_ups(
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_workspace),
):
    query = db.query(FollowUp).join(Organization).filter(Organization.workspace_id == workspace.id)
    
    if status:
        query = query.filter(FollowUp.status == FollowUpStatus(status))
    
    followups = query.order_by(FollowUp.due_date).all()
    return [FollowUpResponse.model_validate(f) for f in followups]


@app.post("/api/follow-ups/{followup_id}/status")
async def update_followup_status(
    followup_id: str,
    status: str = Form(...),
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_workspace),
):
    followup = db.query(FollowUp).join(Organization).filter(
        FollowUp.id == followup_id,
        Organization.workspace_id == workspace.id
    ).first()
    if not followup:
        raise HTTPException(404, "Follow-up not found")
    
    followup.status = FollowUpStatus(status)
    db.commit()
    
    return {"success": True, "status": status}


# ============================================================
# AUDIT LOG ENDPOINTS
# ============================================================
@app.get("/api/audit-logs", response_model=list[AuditLogResponse])
async def list_audit_logs(
    limit: int = 100,
    db: Session = Depends(get_db),
    workspace: Workspace = Depends(get_workspace),
):
    logs = db.query(AuditLog).filter(AuditLog.workspace_id == workspace.id).order_by(AuditLog.created_at.desc()).limit(limit).all()
    return [AuditLogResponse.model_validate(l) for l in logs]


# ============================================================
# REPORT ENDPOINTS
# ============================================================
@app.get("/api/report", response_model=ReportResponse)
async def get_report(db: Session = Depends(get_db), workspace: Workspace = Depends(get_workspace)):
    orgs = db.query(Organization).filter(Organization.workspace_id == workspace.id).all()
    
    total_discovered = len(orgs)
    total_qualified = sum(1 for o in orgs if o.stage in [OrganizationStage.QUALIFIED, OrganizationStage.DRAFT_READY])
    
    approvals = db.query(OutreachDraft).join(Organization).filter(
        Organization.workspace_id == workspace.id,
        OutreachDraft.approval_status == ApprovalStatus.APPROVED
    ).count()
    
    replies = db.query(Organization).filter(
        Organization.workspace_id == workspace.id,
        Organization.stage == OrganizationStage.REPLIED
    ).count()
    
    meetings = db.query(Organization).filter(
        Organization.workspace_id == workspace.id,
        Organization.stage == OrganizationStage.MEETING
    ).count()
    
    contracts = db.query(Organization).filter(
        Organization.workspace_id == workspace.id,
        Organization.stage == OrganizationStage.WON
    ).count()
    
    # By stage
    by_stage = {}
    for stage in OrganizationStage:
        by_stage[stage.value] = sum(1 for o in orgs if o.stage == stage)
    
    # By track
    by_track = {}
    for track in MissionTrack:
        by_track[track.value] = sum(1 for o in orgs if o.industry_track == track)
    
    avg_score = sum(o.lead_score for o in orgs) / len(orgs) if orgs else 0
    
    return ReportResponse(
        total_discovered=total_discovered,
        total_qualified=total_qualified,
        total_approvals=approvals,
        total_replies=replies,
        total_meetings=meetings,
        total_contracts=contracts,
        organizations_by_stage=by_stage,
        organizations_by_track=by_track,
        average_lead_score=round(avg_score, 1),
    )


# ============================================================
# CONFIG/UTILITY ENDPOINTS
# ============================================================
@app.get("/api/config/epistemic-categories")
async def get_epistemic_categories():
    return EPISTEMIC_CATEGORY_CONFIG


@app.get("/api/config/nextgen-divisions")
async def get_nextgen_divisions():
    return NEXTGEN_DIVISIONS


@app.get("/api/config/mission-tracks")
async def get_mission_tracks():
    return [
        {"value": t.value, "label": t.value.replace("_", " ").title()}
        for t in MissionTrack
    ]


@app.get("/api/config/organization-stages")
async def get_organization_stages():
    return [
        {"value": s.value, "label": s.value.replace("_", " ").title()}
        for s in OrganizationStage
    ]


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)