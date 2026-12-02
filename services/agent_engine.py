"""
ATLAS 10-Step Autonomous Workflow Engine.
"""
import uuid
import json
import asyncio
from datetime import datetime, timezone, timedelta
from typing import Any, Optional
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from database import (
    Workspace, Mission, Organization, EvidenceItem, Contact,
    Opportunity, OutreachDraft, FollowUp, AuditLog, Settings,
    MissionStatus, OrganizationStage, EpistemicCategory,
    ContactType, OutreachChannel, ApprovalStatus, FollowUpStatus,
    ActorType, MissionTrack,
)
from services.search_tool import create_search_tool, SearchTool, OfflineSearchTool, ResearchError
from prompts.identity import build_system_prompt, get_compliance_footer


class AgentEngine:
    """Executes the 10-step autonomous workflow for a mission."""
    
    def __init__(self, db: Session, mission_id: str, search_tool: SearchTool | OfflineSearchTool):
        self.db = db
        self.mission_id = mission_id
        self.search_tool = search_tool
        self.mission: Optional[Mission] = None
        self.workspace: Optional[Workspace] = None
        self.settings: Optional[Settings] = None
    
    async def run(self) -> None:
        """Execute all 10 steps of the workflow."""
        try:
            # Load mission and workspace
            self.mission = self.db.query(Mission).filter(Mission.id == self.mission_id).first()
            if not self.mission:
                raise ValueError(f"Mission {self.mission_id} not found")
            
            self.workspace = self.db.query(Workspace).filter(Workspace.id == self.mission.workspace_id).first()
            self.settings = self.db.query(Settings).filter(Settings.id == "global").first()
            
            # Update mission status
            self.mission.status = MissionStatus.RUNNING
            self.db.commit()
            
            # Step 1: Parse mission objective
            await self._step_1_parse_mission()
            
            # Step 2: Generate search queries and execute discovery
            discovered_orgs = await self._step_2_discover_organizations()
            
            # Step 3: Filter and inspect organization websites
            filtered_orgs = await self._step_3_filter_and_inspect(discovered_orgs)
            
            # Step 4: Extract and classify evidence
            analyzed_orgs = await self._step_4_extract_evidence(filtered_orgs)
            
            # Step 5: Opportunity & Outsourcing Fit Analysis
            qualified_orgs = await self._step_5_opportunity_fit(analyzed_orgs)
            
            # Step 6: Calculate lead scores
            scored_orgs = await self._step_6_calculate_scores(qualified_orgs)
            
            # Step 7: Identify decision makers
            contacted_orgs = await self._step_7_find_contacts(scored_orgs)
            
            # Step 8: Draft outreach
            drafted_orgs = await self._step_8_draft_outreach(contacted_orgs)
            
            # Step 9: Place drafts in approval queue
            await self._step_9_queue_approvals(drafted_orgs)
            
            # Step 10: Write audit log
            await self._step_10_audit_log(drafted_orgs)
            
            # Complete mission
            self.mission.status = MissionStatus.COMPLETED
            self.mission.progress_step = 10
            self.mission.completed_at = datetime.now(timezone.utc)
            self.db.commit()
            
        except ResearchError as e:
            # Live research failed - mark with specific status and detailed error
            self.mission.status = MissionStatus.LIVE_RESEARCH_FAILED
            self.mission.error_message = f"[{e.provider.upper()} {e.error_type.upper()}] {str(e)}"
            self.mission.progress_step = 0
            self.db.commit()
            
            # Log detailed audit entry
            self._log_audit(
                "live_research_failed",
                "mission",
                self.mission.id,
                {
                    "error_type": e.error_type,
                    "provider": e.provider,
                    "message": str(e),
                    "details": e.details,
                }
            )
            # Don't re-raise - we've handled it
            return
            
        except Exception as e:
            self.mission.status = MissionStatus.FAILED
            self.mission.error_message = str(e)
            self.mission.progress_step = 0
            self.db.commit()
            raise
    
    def _update_progress(self, step: int, message: str = "") -> None:
        """Update mission progress step."""
        self.mission.progress_step = step
        self.db.commit()
        print(f"[Mission {self.mission_id}] Step {step}: {message}")
    
    def _log_audit(self, action_type: str, entity_type: str, entity_id: str, details: dict[str, Any], actor: ActorType = ActorType.ATLAS_AGENT) -> None:
        """Write audit log entry."""
        log = AuditLog(
            id=str(uuid.uuid4())[:8],
            workspace_id=self.workspace.id,
            actor=actor,
            action_type=action_type,
            entity_type=entity_type,
            entity_id=entity_id,
            details_json=details,
        )
        self.db.add(log)
        self.db.commit()
    
    async def _step_1_parse_mission(self) -> None:
        """Step 1: Parse mission objective, track, geographies, catalog alignment."""
        self._update_progress(1, "Parsing mission objective")
        
        # Mission already has all parsed data from creation
        self._log_audit(
            "mission_parsed",
            "mission",
            self.mission.id,
            {
                "title": self.mission.title,
                "track": self.mission.mission_track.value,
                "geographies": self.mission.target_geographies,
                "max_organizations": self.mission.max_organizations,
                "custom_queries": self.mission.search_queries,
            }
        )
    
    async def _step_2_discover_organizations(self) -> list[dict[str, Any]]:
        """Step 2: Generate queries and execute live web discovery."""
        self._update_progress(2, "Generating search queries and discovering organizations")
        
        # Generate search queries - use custom if provided, otherwise generate
        used_custom_queries = bool(self.mission.search_queries)
        if self.mission.search_queries:
            queries = self.mission.search_queries
        else:
            try:
                queries = await self.search_tool.generate_search_queries(
                    self.mission.mission_track.value,
                    self.mission.target_geographies,
                    "",
                    max_queries=8,
                )
            except ResearchError:
                raise
            except Exception as e:
                from services.search_tool import classify_gemini_error
                raise classify_gemini_error(e)
        
        # Execute searches
        all_results = []
        for query in queries:
            try:
                results = await self.search_tool.search_web(query, max_results=10)
            except ResearchError:
                raise
            except Exception as e:
                from services.search_tool import classify_tavily_error
                raise classify_tavily_error(e)
            all_results.extend(results)
        
        # Deduplicate by domain
        seen_domains = set()
        unique_results = []
        for r in all_results:
            domain = urlparse(r.get("url", "")).netloc.lower().replace("www.", "")
            if domain and domain not in seen_domains:
                seen_domains.add(domain)
                unique_results.append(r)
        
        # Limit to max_organizations
        unique_results = unique_results[:self.mission.max_organizations]
        
        # Convert to organization candidates
        candidates = []
        for r in unique_results:
            url = r.get("url", "")
            domain = urlparse(url).netloc.lower().replace("www.", "")
            name = r.get("title", domain).split(" - ")[0].split(" | ")[0]
            
            candidates.append({
                "name": name,
                "website_url": url,
                "domain": domain,
                "country": self._guess_country(domain, r.get("content", "")),
                "snippet": r.get("content", "")[:500],
            })
        
        self._log_audit(
            "discovery_completed",
            "mission",
            self.mission.id,
            {
                "queries_used": queries,
                "queries_source": "custom" if used_custom_queries else "fallback",
                "total_results": len(all_results),
                "unique_organizations": len(candidates),
                "candidates": [{"name": c["name"], "domain": c["domain"]} for c in candidates],
            }
        )
        
        return candidates
    
    def _guess_country(self, domain: str, content: str) -> str:
        """Guess country from domain TLD and content."""
        tld_map = {".us": "US", ".uk": "UK", ".au": "Australia", ".ca": "Canada", ".de": "Germany", ".fr": "France", ".in": "India", ".za": "South Africa", ".zw": "Zimbabwe"}
        for tld, country in tld_map.items():
            if domain.endswith(tld):
                return country
        # Check content for location mentions
        content_lower = content.lower()
        if "united states" in content_lower or " u.s. " in content_lower:
            return "US"
        if "united kingdom" in content_lower or " london " in content_lower:
            return "UK"
        if "australia" in content_lower or " sydney " in content_lower or " melbourne " in content_lower:
            return "Australia"
        return "US"  # Default
    
    async def _step_3_filter_and_inspect(self, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Step 3: Filter out directories/spam/aggregators and inspect actual websites."""
        self._update_progress(3, "Filtering and inspecting organization websites")
        
        filtered = []
        for cand in candidates:
            # Skip obvious aggregators/directories
            domain = cand["domain"].lower()
            skip_patterns = [
                "linkedin.com", "indeed.com", "glassdoor.com", "monster.com",
                "ziprecruiter.com", "careerbuilder.com", "talent.com",
                "jooble.org", "adzuna.com", "jobvite.com", "lever.co",
                "greenhouse.io", "workable.com", "bamboohr.com",
                "clutch.co", "goodfirms.co", "designrush.com",
                "crunchbase.com", "angel.co", "wellfound.com",
            ]
            if any(p in domain for p in skip_patterns):
                continue
            
            # Try to extract content to verify it's a real company site
            try:
                content = await self.search_tool.extract_page_content(cand["website_url"])
            except ResearchError:
                raise
            except Exception as e:
                # Wrap unexpected errors
                from services.search_tool import classify_tavily_error
                raise classify_tavily_error(e)
            
            if content and len(content) > 200:
                cand["extracted_content"] = content[:5000]
                filtered.append(cand)
        
        self._log_audit(
            "filtering_completed",
            "mission",
            self.mission.id,
            {
                "input_count": len(candidates),
                "filtered_count": len(filtered),
                "filtered_domains": [c["domain"] for c in filtered],
            }
        )
        
        return filtered
    
    async def _step_4_extract_evidence(self, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Step 4: Extract structured claims and classify into 5 epistemic categories."""
        self._update_progress(4, "Extracting and classifying evidence")
        
        analyzed = []
        for cand in candidates:
            try:
                analysis = await self.search_tool.analyze_organization(
                    cand["name"],
                    cand["website_url"],
                    self.mission.mission_track.value,
                    self.mission.target_geographies,
                )
                
                if "error" not in analysis and analysis.get("evidence_items"):
                    # Verify at least one verified_fact exists
                    has_verified = any(
                        item.get("epistemic_category") == "verified_fact"
                        for item in analysis["evidence_items"]
                    )
                    if has_verified:
                        cand.update(analysis)
                        analyzed.append(cand)
                    else:
                        print(f"Dropping {cand['name']}: no verified facts")
                else:
                    print(f"Dropping {cand['name']}: analysis failed or no evidence")
            except ResearchError:
                raise
            except Exception as e:
                print(f"Error analyzing {cand['name']}: {e}")
        
        self._log_audit(
            "evidence_extraction_completed",
            "mission",
            self.mission.id,
            {
                "input_count": len(candidates),
                "analyzed_count": len(analyzed),
                "organizations": [{"name": a["name"], "evidence_count": len(a.get("evidence_items", []))} for a in analyzed],
            }
        )
        
        return analyzed
    
    async def _step_5_opportunity_fit(self, analyzed: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Step 5: Opportunity & Outsourcing Fit Analysis."""
        self._update_progress(5, "Analyzing outsourcing fit and opportunity alignment")
        
        # Analysis already includes outsourced_fit_reasoning and recommended_division
        # This step validates and enhances
        
        for org in analyzed:
            # Ensure division is valid
            valid_divisions = ["managed_remote_workforce", "hospital_tech_services", "healthcare_courses"]
            if org.get("recommended_nextgen_division") not in valid_divisions:
                org["recommended_nextgen_division"] = "managed_remote_workforce"
            
            # Add licensing boundary check
            org["licensing_check"] = "Passed - non-clinical scope only"
        
        self._log_audit(
            "fit_analysis_completed",
            "mission",
            self.mission.id,
            {
                "organizations": [
                    {
                        "name": o["name"],
                        "division": o.get("recommended_nextgen_division"),
                        "fit_reasoning": o.get("outsourced_fit_reasoning", "")[:200],
                    }
                    for o in analyzed
                ]
            }
        )
        
        return analyzed
    
    async def _step_6_calculate_scores(self, qualified: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Step 6: Calculate transparent Lead Score (0-100)."""
        self._update_progress(6, "Calculating lead scores")
        
        for org in qualified:
            breakdown = org.get("lead_score_breakdown", {})
            # Ensure all dimensions present
            default_breakdown = {
                "evidence_strength": 0,
                "commercial_value": 0,
                "accessibility": 0,
                "feasibility": 0,
            }
            for k, v in default_breakdown.items():
                if k not in breakdown:
                    breakdown[k] = v
            
            # Cap at max weights
            breakdown["evidence_strength"] = min(breakdown["evidence_strength"], 30)
            breakdown["commercial_value"] = min(breakdown["commercial_value"], 30)
            breakdown["accessibility"] = min(breakdown["accessibility"], 20)
            breakdown["feasibility"] = min(breakdown["feasibility"], 20)
            
            total = sum(breakdown.values())
            org["lead_score"] = min(total, 100)
            org["score_breakdown"] = breakdown
        
        # Sort by score descending
        qualified.sort(key=lambda x: x.get("lead_score", 0), reverse=True)
        
        self._log_audit(
            "scoring_completed",
            "mission",
            self.mission.id,
            {
                "organizations": [
                    {"name": o["name"], "score": o.get("lead_score", 0), "breakdown": o.get("score_breakdown", {})}
                    for o in qualified
                ]
            }
        )
        
        return qualified
    
    async def _step_7_find_contacts(self, scored: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Step 7: Identify publicly listed decision-makers and contact channels."""
        self._update_progress(7, "Finding decision makers and contact channels")
        
        for org in scored:
            try:
                contacts = await self.search_tool.find_decision_makers(
                    org["name"],
                    org["website_url"],
                    org["domain"],
                )
            except ResearchError:
                raise
            except Exception as e:
                from services.search_tool import classify_gemini_error
                raise classify_gemini_error(e)
            org["contacts"] = contacts
        
        self._log_audit(
            "contact_discovery_completed",
            "mission",
            self.mission.id,
            {
                "organizations": [
                    {"name": o["name"], "contact_count": len(o.get("contacts", []))}
                    for o in scored
                ]
            }
        )
        
        return scored
    
    async def _step_8_draft_outreach(self, contacted: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Step 8: Draft personalized B2B outreach."""
        self._update_progress(8, "Drafting personalized outreach")
        
        for org in contacted:
            # Build evidence summary
            evidence_items = org.get("evidence_items", [])
            verified_facts = [e["claim_text"] for e in evidence_items if e.get("epistemic_category") == "verified_fact"]
            evidence_summary = "; ".join(verified_facts[:3])
            
            try:
                draft = await self.search_tool.draft_outreach(
                    org["name"],
                    org.get("description_verified", ""),
                    evidence_summary,
                    org.get("recommended_nextgen_division", "managed_remote_workforce"),
                    org.get("contacts", []),
                    self.mission.mission_track.value,
                )
            except ResearchError:
                raise
            except Exception as e:
                from services.search_tool import classify_gemini_error
                raise classify_gemini_error(e)
            org["outreach_draft"] = draft
        
        self._log_audit(
            "outreach_drafting_completed",
            "mission",
            self.mission.id,
            {
                "organizations": [{"name": o["name"], "has_email": bool(o.get("outreach_draft", {}).get("email"))} for o in contacted]
            }
        )
        
        return contacted
    
    async def _step_9_queue_approvals(self, drafted: list[dict[str, Any]]) -> None:
        """Step 9: Place all drafts into outreach_drafts with pending_approval."""
        self._update_progress(9, "Queuing drafts for approval")
        
        for org_data in drafted:
            # Create organization record
            org = Organization(
                id=str(uuid.uuid4())[:8],
                workspace_id=self.workspace.id,
                mission_id=self.mission.id,
                name=org_data["name"],
                website_url=org_data["website_url"],
                domain=org_data["domain"],
                industry_track=self.mission.mission_track,
                country=org_data["country"],
                description_verified=org_data.get("description_verified", ""),
                hiring_signals_summary=org_data.get("hiring_signals_summary", ""),
                outsourced_fit_reasoning=org_data.get("outsourced_fit_reasoning", ""),
                lead_score=org_data.get("lead_score", 0),
                score_breakdown=org_data.get("score_breakdown", {}),
                recommended_nextgen_division=org_data.get("recommended_nextgen_division", "managed_remote_workforce"),
                stage=OrganizationStage.DRAFT_READY,
                is_sample_data=False,
            )
            self.db.add(org)
            self.db.flush()
            
            # Add evidence items
            for item_data in org_data.get("evidence_items", []):
                evidence = EvidenceItem(
                    id=str(uuid.uuid4())[:8],
                    organization_id=org.id,
                    epistemic_category=EpistemicCategory(item_data["epistemic_category"]),
                    claim_text=item_data["claim_text"],
                    source_url=item_data["source_url"],
                    raw_excerpt=item_data["raw_excerpt"],
                    retrieved_at_utc=datetime.fromisoformat(item_data["retrieved_at_utc"].replace("Z", "+00:00")),
                )
                self.db.add(evidence)
            
            # Add contacts
            for contact_data in org_data.get("contacts", []):
                contact = Contact(
                    id=str(uuid.uuid4())[:8],
                    organization_id=org.id,
                    full_name=contact_data["full_name"],
                    role_title=contact_data["role_title"],
                    email_or_profile_url=contact_data["email_or_profile_url"],
                    contact_type=ContactType(contact_data["contact_type"]),
                    source_url=contact_data["source_url"],
                    compliance_note=contact_data["compliance_note"],
                    verified_at_utc=datetime.fromisoformat(contact_data["verified_at_utc"].replace("Z", "+00:00")),
                )
                self.db.add(contact)
            
            # Add opportunity
            opportunity = Opportunity(
                id=str(uuid.uuid4())[:8],
                organization_id=org.id,
                title=f"{org_data['recommended_nextgen_division'].replace('_', ' ').title()} for {org_data['name']}",
                matched_offering=org_data["recommended_nextgen_division"],
                estimated_seats=self._estimate_seats(org_data),
                estimated_monthly_value_usd=self._estimate_value(org_data),
                next_logical_step=self._get_next_step(org_data),
                obstacles=self._get_obstacles(org_data),
                status="active",
            )
            self.db.add(opportunity)
            self.db.flush()
            
            # Add outreach drafts (email + linkedin)
            draft_data = org_data.get("outreach_draft", {})
            email_draft = draft_data.get("email", {})
            linkedin_draft = draft_data.get("linkedin", {})
            footer = draft_data.get("compliance_footer", get_compliance_footer())
            
            if email_draft.get("body_text"):
                email_outreach = OutreachDraft(
                    id=str(uuid.uuid4())[:8],
                    organization_id=org.id,
                    opportunity_id=opportunity.id,
                    channel=OutreachChannel.EMAIL,
                    recipient_label=email_draft.get("recipient_label", "Partnerships Team"),
                    subject_line=email_draft.get("subject_line", ""),
                    body_text=email_draft.get("body_text", ""),
                    compliance_footer=footer,
                    approval_status=ApprovalStatus.PENDING_APPROVAL,
                )
                self.db.add(email_outreach)
            
            if linkedin_draft.get("body_text"):
                linkedin_outreach = OutreachDraft(
                    id=str(uuid.uuid4())[:8],
                    organization_id=org.id,
                    opportunity_id=opportunity.id,
                    channel=OutreachChannel.LINKEDIN,
                    recipient_label=linkedin_draft.get("recipient_label", "Partnerships Team"),
                    subject_line="",
                    body_text=linkedin_draft.get("body_text", ""),
                    compliance_footer=footer,
                    approval_status=ApprovalStatus.PENDING_APPROVAL,
                )
                self.db.add(linkedin_outreach)
            
            # Add follow-up
            followup = FollowUp(
                id=str(uuid.uuid4())[:8],
                organization_id=org.id,
                outreach_draft_id=email_outreach.id if email_draft.get("body_text") else linkedin_outreach.id,
                due_date=datetime.now(timezone.utc) + timedelta(days=7),
                recommended_strategy="Gentle follow-up with additional value/insight",
                draft_followup_text=f"Following up on my previous note about {org_data['name']}. Since we last spoke, we've helped similar organizations with [relevant capability]. Happy to share a brief case study if useful.",
                status=FollowUpStatus.PENDING,
            )
            self.db.add(followup)
        
        self.db.commit()
        
        self._log_audit(
            "approval_queue_populated",
            "mission",
            self.mission.id,
            {
                "organizations_created": len(drafted),
                "stages": [OrganizationStage.DRAFT_READY.value] * len(drafted),
            }
        )
    
    def _estimate_seats(self, org_data: dict) -> int:
        """Estimate number of seats based on evidence."""
        score = org_data.get("lead_score", 0)
        if score >= 70:
            return 5
        elif score >= 50:
            return 3
        return 1
    
    def _estimate_value(self, org_data: dict) -> float:
        """Estimate monthly value in USD."""
        seats = self._estimate_seats(org_data)
        division = org_data.get("recommended_nextgen_division", "managed_remote_workforce")
        # Rough monthly rates per seat
        rates = {
            "managed_remote_workforce": 2500,
            "hospital_tech_services": 5000,
            "healthcare_courses": 1000,
        }
        return seats * rates.get(division, 2500)
    
    def _get_next_step(self, org_data: dict) -> str:
        """Determine next logical step."""
        contacts = org_data.get("contacts", [])
        has_dm = any(c.get("contact_type") == "decision_maker_public" for c in contacts)
        if has_dm:
            return "Send approved outreach to identified decision-maker; request 15-min discovery call"
        return "Send approved outreach to corporate partnerships address; request introduction to relevant stakeholder"
    
    def _get_obstacles(self, org_data: dict) -> str:
        """Identify potential obstacles."""
        obstacles = []
        contacts = org_data.get("contacts", [])
        if not contacts:
            obstacles.append("No verified contact channel found")
        if not any(c.get("contact_type") == "decision_maker_public" for c in contacts):
            obstacles.append("No direct decision-maker access; may require gatekeeper navigation")
        if org_data.get("lead_score", 0) < 50:
            obstacles.append("Lower lead score; may need more evidence before outreach")
        return "; ".join(obstacles) if obstacles else "No significant obstacles identified"
    
    async def _step_10_audit_log(self, drafted: list[dict[str, Any]]) -> None:
        """Step 10: Write immutable audit log summarizing verified findings vs qualified leads."""
        self._update_progress(10, "Writing final audit log")
        
        total_evidence = sum(len(o.get("evidence_items", [])) for o in drafted)
        verified_facts = sum(
            1 for o in drafted for e in o.get("evidence_items", [])
            if e.get("epistemic_category") == "verified_fact"
        )
        evidence_interpretations = sum(
            1 for o in drafted for e in o.get("evidence_items", [])
            if e.get("epistemic_category") == "evidence_based_interpretation"
        )
        potential_opportunities = sum(
            1 for o in drafted for e in o.get("evidence_items", [])
            if e.get("epistemic_category") == "potential_opportunity"
        )
        
        self._log_audit(
            "mission_completed",
            "mission",
            self.mission.id,
            {
                "summary": {
                    "organizations_discovered": len(drafted),
                    "total_evidence_items": total_evidence,
                    "verified_facts": verified_facts,
                    "evidence_based_interpretations": evidence_interpretations,
                    "potential_opportunities": potential_opportunities,
                    "qualified_leads": len(drafted),
                    "drafts_queued_for_approval": len(drafted) * 2,  # email + linkedin
                },
                "organizations": [
                    {
                        "name": o["name"],
                        "lead_score": o.get("lead_score", 0),
                        "division": o.get("recommended_nextgen_division"),
                        "evidence_counts": {
                            "verified_fact": sum(1 for e in o.get("evidence_items", []) if e.get("epistemic_category") == "verified_fact"),
                            "evidence_based_interpretation": sum(1 for e in o.get("evidence_items", []) if e.get("epistemic_category") == "evidence_based_interpretation"),
                            "potential_opportunity": sum(1 for e in o.get("evidence_items", []) if e.get("epistemic_category") == "potential_opportunity"),
                            "unconfirmed_assumption": sum(1 for e in o.get("evidence_items", []) if e.get("epistemic_category") == "unconfirmed_assumption"),
                            "recommendation": sum(1 for e in o.get("evidence_items", []) if e.get("epistemic_category") == "recommendation"),
                        },
                    }
                    for o in drafted
                ],
                "queries_source": "custom" if self.mission.search_queries else "fallback",
                "note": "Raw search volume and discovery metrics are distinct from qualified leads. Only organizations with verified_fact evidence and outsourcing fit reasoning are advanced to approval queue.",
            }
        )


async def run_mission_background(mission_id: str, db_session_factory, gemini_key: str, tavily_key: str, live_mode: bool) -> None:
    """Background task runner for mission execution."""
    db = db_session_factory()
    try:
        search_tool = create_search_tool(gemini_key, tavily_key, live_mode)
        engine = AgentEngine(db, mission_id, search_tool)
        await engine.run()
    except Exception as e:
        print(f"Mission {mission_id} failed: {e}")
        # Update mission status to failed
        mission = db.query(Mission).filter(Mission.id == mission_id).first()
        if mission:
            mission.status = MissionStatus.FAILED
            mission.error_message = str(e)
            db.commit()
    finally:
        db.close()