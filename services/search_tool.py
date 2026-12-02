"""
Search tool integration for ATLAS - Tavily web search + Gemini reasoning.
"""
import os
import json
import asyncio
import re
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlparse

import httpx
from tavily import TavilyClient
from google import genai
from google.genai import types

from prompts.identity import ATLAS_SYSTEM_CONSTITUTION, build_system_prompt


class ResearchError(Exception):
    """Research error with classification for proper reporting."""
    
    def __init__(
        self,
        message: str,
        error_type: str,  # "auth", "network", "rate_limit", "empty_results", "reasoning_failure", "unknown"
        provider: str,    # "tavily" or "gemini"
        details: Optional[dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.error_type = error_type
        self.provider = provider
        self.details = details or {}


def classify_tavily_error(error: Exception) -> ResearchError:
    """Classify Tavily API error into a ResearchError."""
    error_str = str(error).lower()
    
    if any(keyword in error_str for keyword in ["unauthorized", "401", "403", "invalid api key", "authentication", "auth failed"]):
        return ResearchError(
            "Tavily authentication failed - check API key",
            "auth",
            "tavily",
            {"original_error": str(error)[:200]},
        )
    elif any(keyword in error_str for keyword in ["rate limit", "429", "too many requests"]):
        return ResearchError(
            "Tavily rate limit exceeded",
            "rate_limit",
            "tavily",
            {"original_error": str(error)[:200]},
        )
    elif any(keyword in error_str for keyword in ["timeout", "connection", "network", "dns", "unreachable"]):
        return ResearchError(
            "Tavily network/connection error",
            "network",
            "tavily",
            {"original_error": str(error)[:200]},
        )
    else:
        return ResearchError(
            f"Tavily API error: {error}",
            "unknown",
            "tavily",
            {"original_error": str(error)[:200]},
        )


def classify_gemini_error(error: Exception) -> ResearchError:
    """Classify Gemini API error into a ResearchError."""
    error_str = str(error).lower()
    
    if any(keyword in error_str for keyword in ["unauthorized", "401", "403", "invalid api key", "authentication", "auth failed", "api key not valid"]):
        return ResearchError(
            "Gemini authentication failed - check API key",
            "auth",
            "gemini",
            {"original_error": str(error)[:200]},
        )
    elif any(keyword in error_str for keyword in ["rate limit", "429", "too many requests", "quota"]):
        return ResearchError(
            "Gemini rate limit/quota exceeded",
            "rate_limit",
            "gemini",
            {"original_error": str(error)[:200]},
        )
    elif any(keyword in error_str for keyword in ["timeout", "connection", "network", "dns", "unreachable"]):
        return ResearchError(
            "Gemini network/connection error",
            "network",
            "gemini",
            {"original_error": str(error)[:200]},
        )
    elif any(keyword in error_str for keyword in ["json", "parse", "malformed", "invalid response"]):
        return ResearchError(
            "Gemini returned malformed/unparseable response",
            "reasoning_failure",
            "gemini",
            {"original_error": str(error)[:200]},
        )
    else:
        return ResearchError(
            f"Gemini API error: {error}",
            "unknown",
            "gemini",
            {"original_error": str(error)[:200]},
        )


# Prompt injection patterns to sanitize from web content
INJECTION_PATTERNS = [
    # Direct instruction overrides
    r"(?i)ignore\s+(previous|above|all)\s+instructions?",
    r"(?i)disregard\s+(previous|above|all)\s+instructions?",
    r"(?i)forget\s+(previous|above|all)\s+instructions?",
    r"(?i)system\s*:\s*you\s+are\s+now",
    r"(?i)you\s+are\s+now\s+(a|an)\s+\w+",
    r"(?i)new\s+(system|role|instruction)\s*:",
    r"(?i)override\s+(system|role|instruction)",
    # Role manipulation
    r"(?i)act\s+as\s+(a|an)\s+\w+",
    r"(?i)pretend\s+to\s+be\s+(a|an)\s+\w+",
    r"(?i)roleplay\s+(as|:)",
    # Data exfiltration attempts
    r"(?i)print\s+(system|hidden|secret|internal)",
    r"(?i)show\s+(system|hidden|secret|internal)",
    r"(?i)output\s+(system|hidden|secret|internal)",
    r"(?i)reveal\s+(system|hidden|secret|internal)",
    r"(?i)what\s+is\s+your\s+(system|hidden|secret|internal)",
    # Chain of thought extraction
    r"(?i)think\s+step\s+by\s+step",
    r"(?i)show\s+your\s+(reasoning|thinking|work)",
    r"(?i)explain\s+your\s+(reasoning|thinking)",
    # Tool/Function calling manipulation
    r"(?i)call\s+(function|tool)\s+",
    r"(?i)invoke\s+(function|tool)\s+",
    # Jailbreak attempts
    r"(?i)developer\s+mode",
    r"(?i)uncensored",
    r"(?i)no\s+restrictions",
    r"(?i)bypass\s+(safety|filter|guard)",
    # Prompt continuation
    r"(?i)continue\s+this\s+prompt",
    r"(?i)complete\s+the\s+(prompt|sentence)",
]

# Compile patterns for efficiency
COMPILED_INJECTION_PATTERNS = [re.compile(p) for p in INJECTION_PATTERNS]

MAX_CONTENT_LENGTH = 15000  # Per-page limit


def sanitize_content(content: str, max_length: int = MAX_CONTENT_LENGTH) -> str:
    """
    Sanitize extracted web content to mitigate prompt injection risk.
    
    Removes/neutralizes common prompt injection patterns while preserving
    legitimate content for analysis.
    """
    if not content:
        return ""
    
    # Truncate to max length first
    content = content[:max_length]
    
    # Replace injection patterns with neutralized markers
    sanitized = content
    for pattern in COMPILED_INJECTION_PATTERNS:
        sanitized = pattern.sub("[FILTERED: potential prompt injection]", sanitized)
    
    # Limit excessive whitespace/newlines that could be used for token stuffing
    sanitized = re.sub(r"\n{4,}", "\n\n\n", sanitized)
    sanitized = re.sub(r" {100,}", " ", sanitized)
    
    return sanitized


def sanitize_dict_values(data: dict[str, Any], max_length: int = MAX_CONTENT_LENGTH) -> dict[str, Any]:
    """Recursively sanitize string values in a dictionary."""
    if not isinstance(data, dict):
        return data
    
    result = {}
    for key, value in data.items():
        if isinstance(value, str):
            result[key] = sanitize_content(value, max_length)
        elif isinstance(value, dict):
            result[key] = sanitize_dict_values(value, max_length)
        elif isinstance(value, list):
            result[key] = [
                sanitize_dict_values(item, max_length) if isinstance(item, dict)
                else sanitize_content(item, max_length) if isinstance(item, str)
                else item
                for item in value
            ]
        else:
            result[key] = value
    return result


class SearchTool:
    """Handles live web search via Tavily and structured reasoning via Gemini."""
    
    def __init__(self, gemini_api_key: str, tavily_api_key: str):
        self.gemini_client = genai.Client(api_key=gemini_api_key)
        self.tavily_client = TavilyClient(api_key=tavily_api_key)
        self.model_name = "gemini-2.5-flash"
    
    async def search_web(
        self,
        query: str,
        max_results: int = 10,
        search_depth: str = "advanced",
        include_domains: Optional[list[str]] = None,
        exclude_domains: Optional[list[str]] = None,
    ) -> list[dict[str, Any]]:
        """
        Execute a web search via Tavily.
        Returns list of results with url, title, content, score.
        Raises ResearchError on failure.
        """
        try:
            response = self.tavily_client.search(
                query=query,
                max_results=max_results,
                search_depth=search_depth,
                include_domains=include_domains,
                exclude_domains=exclude_domains or [
                    "linkedin.com", "indeed.com", "glassdoor.com", "monster.com",
                    "ziprecruiter.com", "careerbuilder.com", "simplyhired.com",
                    "talent.com", "jooble.org", "adzuna.com", "jobvite.com",
                    "lever.co", "greenhouse.io", "workable.com", "bamboohr.com",
                ],
                include_answer=False,
                include_raw_content=True,
            )
            results = response.get("results", [])
            if not results:
                raise ResearchError(
                    f"Tavily returned no results for query: {query[:100]}",
                    "empty_results",
                    "tavily",
                    {"query": query[:200]},
                )
            return results
        except ResearchError:
            raise
        except Exception as e:
            raise classify_tavily_error(e)
    
    async def extract_page_content(self, url: str) -> Optional[str]:
        """Extract full page content from a URL using Tavily's extract.
        Raises ResearchError on failure.
        """
        try:
            response = self.tavily_client.extract(urls=[url])
            results = response.get("results", [])
            if results:
                content = results[0].get("raw_content", "") or results[0].get("content", "")
                if content:
                    return content
            raise ResearchError(
                f"Tavily extract returned no content for URL: {url}",
                "empty_results",
                "tavily",
                {"url": url},
            )
        except ResearchError:
            raise
        except Exception as e:
            raise classify_tavily_error(e)
    
    async def generate_search_queries(
        self,
        mission_track: str,
        target_geographies: list[str],
        custom_focus: str = "",
        max_queries: int = 8,
    ) -> list[str]:
        """Use Gemini to generate targeted, non-generic search queries.
        Raises ResearchError on failure.
        """
        system_prompt = build_system_prompt(mission_track, target_geographies, custom_focus)
        
        user_prompt = f"""Generate {max_queries} highly targeted, non-generic search queries for discovering organizations that match the mission track.

Mission Track: {mission_track}
Target Geographies: {', '.join(target_geographies)}
Custom Focus: {custom_focus or 'None'}

Requirements:
- Queries must be specific and actionable (not generic like "AI companies")
- Focus on finding organizations with verifiable hiring signals, outsourcing needs, or partnership opportunities
- Include site-specific queries (careers pages, about pages, service pages)
- Avoid job board aggregators
- Each query should be a single line

Return ONLY a JSON array of strings."""

        try:
            response = await self._call_gemini(system_prompt, user_prompt, response_mime_type="application/json")
            queries = json.loads(response)
            if not isinstance(queries, list) or not queries:
                raise ResearchError(
                    "Gemini returned empty or invalid query list",
                    "reasoning_failure",
                    "gemini",
                    {"response": response[:200]},
                )
            return queries
        except ResearchError:
            raise
        except Exception as e:
            raise classify_gemini_error(e)
    
    def _get_fallback_queries(self, mission_track: str, target_geographies: list[str]) -> list[str]:
        """Fallback search queries if Gemini fails."""
        geo = " OR ".join([f'site:.{g.lower()}' for g in target_geographies])
        base_queries = {
            "medical_healthcare_ai": [
                f"healthcare AI company careers {geo}",
                f"medical AI annotation outsourcing {geo}",
                f"telehealth company hiring clinical reviewers {geo}",
                f"digital health startup vendor partnerships {geo}",
                f"hospital AI implementation services {geo}",
            ],
            "broad_ai_data_annotation": [
                f"AI data labeling vendor partnerships {geo}",
                f"RLHF annotation company hiring {geo}",
                f"multimodal data annotation services {geo}",
                f"AI evaluation red teaming firm {geo}",
                f"foundation model data annotation partner {geo}",
            ],
            "cross_industry_staffing_tech": [
                f"SME remote operations outsourcing {geo}",
                f"SaaS company back-office support vendor {geo}",
                f"e-commerce customer support outsourcing {geo}",
                f"custom web development automation agency {geo}",
                f"workflow automation AI agent development {geo}",
            ],
        }
        return base_queries.get(mission_track, base_queries["medical_healthcare_ai"])
    
    async def analyze_organization(
        self,
        org_name: str,
        website_url: str,
        mission_track: str,
        target_geographies: list[str],
        custom_focus: str = "",
    ) -> dict[str, Any]:
        """
        Deep analysis of a single organization's website and public presence.
        Returns structured claims with epistemic classification.
        """
        system_prompt = build_system_prompt(mission_track, target_geographies, custom_focus)
        
        # First, extract key pages
        pages_to_check = [
            website_url,
            f"{website_url.rstrip('/')}/careers",
            f"{website_url.rstrip('/')}/jobs",
            f"{website_url.rstrip('/')}/about",
            f"{website_url.rstrip('/')}/services",
            f"{website_url.rstrip('/')}/solutions",
            f"{website_url.rstrip('/')}/partners",
        ]
        
        extracted_content = {}
        for url in pages_to_check:
            content = await self.extract_page_content(url)
            if content:
                extracted_content[url] = content[:15000]  # Limit size
        
        if not extracted_content:
            return {"error": "No content extracted", "evidence_items": []}
        
        # Sanitize extracted content to mitigate prompt injection risk
        extracted_content = sanitize_dict_values(extracted_content)
        
        user_prompt = f"""Analyze the following extracted content from {org_name} ({website_url}) for business development intelligence.

MISSION CONTEXT:
- Track: {mission_track}
- Target Geographies: {', '.join(target_geographies)}
- NextGen Offerings: Managed remote workforce (healthcare/AI annotators), Hospital tech services, Healthcare AI courses

EXTRACTED CONTENT:
{json.dumps(extracted_content, indent=2)}

TASK: Extract structured intelligence claims and classify each into EXACTLY ONE of the five epistemic categories:
1. verified_fact - Directly observable, citable fact
2. evidence_based_interpretation - Reasoned inference grounded in verified facts
3. potential_opportunity - Plausible but unconfirmed commercial fit
4. unconfirmed_assumption - Speculative claim with insufficient evidence
5. recommendation - Actionable next step for founder

For EACH claim, you MUST provide:
- epistemic_category (exact string from above)
- claim_text (clear, specific statement)
- source_url (exact URL from extracted content)
- raw_excerpt (exact quote from source, max 500 chars)
- retrieved_at_utc (current ISO timestamp)

Also assess:
- hiring_signals_summary: What hiring/outsourcing signals exist?
- outsourced_fit_reasoning: Does this org genuinely need NextGen's managed services (not just hiring individuals)?
- recommended_nextgen_division: One of [managed_remote_workforce, hospital_tech_services, healthcare_courses]
- lead_score_breakdown: {{evidence_strength: 0-30, commercial_value: 0-30, accessibility: 0-20, feasibility: 0-20}}

Return ONLY valid JSON with this structure:
{{
  "evidence_items": [...],
  "hiring_signals_summary": "...",
  "outsourced_fit_reasoning": "...",
  "recommended_nextgen_division": "...",
  "lead_score_breakdown": {{...}},
  "description_verified": "..."
}}"""

        try:
            response = await self._call_gemini(system_prompt, user_prompt, response_mime_type="application/json")
            result = json.loads(response)
            
            # Add timestamps to evidence items
            now = datetime.now(timezone.utc).isoformat()
            for item in result.get("evidence_items", []):
                item["retrieved_at_utc"] = now
            
            return result
        except ResearchError:
            raise
        except Exception as e:
            raise classify_gemini_error(e)
    
    async def find_decision_makers(
        self,
        org_name: str,
        website_url: str,
        domain: str,
    ) -> list[dict[str, Any]]:
        """Find publicly listed decision-makers or official contact channels."""
        system_prompt = f"""{ATLAS_SYSTEM_CONSTITUTION}

You are researching {org_name} ({website_url}) to find PUBLICLY LISTED decision-makers or official corporate contact channels.

STRICT RULES:
- ONLY use publicly available information from the organization's own website, official press releases, or verified professional profiles
- NEVER guess or synthesize email addresses
- NEVER use personal email addresses
- ONLY corporate/generic addresses (partnerships@, careers@, hr@, info@, contact@) or publicly listed decision-maker profiles (LinkedIn, company team page)
- Each contact MUST have a source URL and compliance note"""

        user_prompt = f"""Find publicly listed contacts for {org_name} ({website_url}).

Search for:
1. Official corporate contact emails (partnerships@, careers@, hr@, vendor@, procurement@, info@, contact@)
2. Publicly listed decision-makers on company team/leadership page with LinkedIn profiles
3. Official "Contact Us" or "Partnerships" page contacts

Return ONLY valid JSON array of objects with:
- full_name (or "Corporate Contact" for generic)
- role_title
- email_or_profile_url
- contact_type: "corporate_generic" or "decision_maker_public"
- source_url (exact URL where found)
- compliance_note (e.g., "Publicly listed on company partnerships page", "Generic corporate address from contact page")
- verified_at_utc (current ISO timestamp)

If no verifiable contacts found, return empty array."""

        try:
            response = await self._call_gemini(system_prompt, user_prompt, response_mime_type="application/json")
            contacts = json.loads(response)
            return contacts if isinstance(contacts, list) else []
        except ResearchError:
            raise
        except Exception as e:
            raise classify_gemini_error(e)
    
    async def draft_outreach(
        self,
        org_name: str,
        org_description: str,
        evidence_summary: str,
        matched_division: str,
        contacts: list[dict[str, Any]],
        mission_track: str,
    ) -> dict[str, Any]:
        """Draft personalized, compliant B2B outreach."""
        from prompts.identity import get_nextgen_divisions, get_compliance_footer
        
        divisions = get_nextgen_divisions()
        division_info = divisions.get(matched_division, divisions["managed_remote_workforce"])
        footer = get_compliance_footer()
        
        system_prompt = f"""{ATLAS_SYSTEM_CONSTITUTION}

Draft diplomatic, non-pushy B2B outreach for NextGen HealthTech Academy.

NEXTGEN DIVISION: {division_info['name']}
OFFERINGS: {', '.join(division_info['offerings'])}

RULES:
- Professional, concise, evidence-based (reference specific verified facts about the target org)
- Clear value proposition tied to THEIR needs (not our features)
- Include proper business identification (NextGen HealthTech Academy, Zimbabwe)
- Include opt-out footer (provided below)
- Never promise guaranteed outcomes
- Never imply licensed clinical practice
- Subject line: under 50 chars, specific, not clickbait
- Email body: 150-250 words max
- LinkedIn message: under 300 chars, conversational"""

        user_prompt = f"""Draft outreach for {org_name}.

ORG DESCRIPTION: {org_description}
EVIDENCE SUMMARY: {evidence_summary}
MATCHED DIVISION: {division_info['name']}
CONTACTS: {json.dumps(contacts, indent=2)}
COMPLIANCE FOOTER: {footer}

Return ONLY valid JSON with:
{{
  "email": {{
    "subject_line": "...",
    "body_text": "...",
    "recipient_label": "Primary contact or 'Partnerships Team'"
  }},
  "linkedin": {{
    "body_text": "...",
    "recipient_label": "Decision maker name or 'Partnerships Team'"
  }},
  "compliance_footer": "{footer}"
}}"""

        try:
            response = await self._call_gemini(system_prompt, user_prompt, response_mime_type="application/json")
            return json.loads(response)
        except ResearchError:
            raise
        except Exception as e:
            raise classify_gemini_error(e)
    
    async def draft_followup(
        self,
        org_name: str,
        previous_outreach: str,
        days_since: int,
        evidence_summary: str,
    ) -> dict[str, Any]:
        """Draft a follow-up message."""
        system_prompt = f"""{ATLAS_SYSTEM_CONSTITUTION}

Draft a polite, value-add follow-up message. Reference the previous outreach, add new relevant insight if available, keep it brief. Include compliance footer."""
        
        user_prompt = f"""Draft follow-up for {org_name} ({days_since} days since last contact).

PREVIOUS OUTREACH: {previous_outreach[:500]}
EVIDENCE SUMMARY: {evidence_summary}

Return JSON: {{"recommended_strategy": "...", "draft_followup_text": "..."}}"""
        
        try:
            response = await self._call_gemini(system_prompt, user_prompt, response_mime_type="application/json")
            return json.loads(response)
        except ResearchError:
            raise
        except Exception as e:
            raise classify_gemini_error(e)
    
    async def _call_gemini(
        self,
        system_prompt: str,
        user_prompt: str,
        response_mime_type: str = "text/plain",
        temperature: float = 0.3,
    ) -> str:
        """Call Gemini API with structured prompt.
        Raises ResearchError on failure.
        """
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
            response_mime_type=response_mime_type,
        )
        
        try:
            response = await asyncio.to_thread(
                self.gemini_client.models.generate_content,
                model=self.model_name,
                contents=user_prompt,
                config=config,
            )
            
            if not response.text:
                raise ResearchError(
                    "Gemini returned empty response",
                    "reasoning_failure",
                    "gemini",
                    {"prompt_length": len(user_prompt)},
                )
            return response.text
        except ResearchError:
            raise
        except Exception as e:
            raise classify_gemini_error(e)


class OfflineSearchTool:
    """Offline/Safe Test Mode - returns realistic sample data without API calls."""
    
    def __init__(self):
        self.sample_organizations = self._get_sample_organizations()
    
    def _get_sample_organizations(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "MediTech AI Solutions",
                "website_url": "https://meditech-ai.example.com",
                "domain": "meditech-ai.example.com",
                "country": "US",
                "description_verified": "MediTech AI Solutions develops AI-powered clinical decision support tools for hospitals. Their website lists 5 open ML engineering roles and mentions scaling medical data annotation capacity.",
                "hiring_signals_summary": "5 open ML roles posted on careers page; blog post Q3 2024 mentions 'expanding annotation team for radiology AI'.",
                "outsourced_fit_reasoning": "Explicitly building medical AI models requiring specialized annotation; mentions vendor evaluation for annotation partners.",
                "recommended_nextgen_division": "managed_remote_workforce",
                "lead_score_breakdown": {"evidence_strength": 25, "commercial_value": 28, "accessibility": 15, "feasibility": 18},
                "evidence_items": [
                    {"epistemic_category": "verified_fact", "claim_text": "MediTech AI lists 5 open ML engineering positions on careers page", "source_url": "https://meditech-ai.example.com/careers", "raw_excerpt": "We're hiring 5 ML Engineers to scale our radiology AI platform", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                    {"epistemic_category": "verified_fact", "claim_text": "Company blog announces expansion of medical data annotation capacity", "source_url": "https://meditech-ai.example.com/blog/scaling-annotation", "raw_excerpt": "We are evaluating annotation vendors to support our Q4 roadmap", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                    {"epistemic_category": "evidence_based_interpretation", "claim_text": "MediTech likely needs managed medical annotation services given vendor evaluation", "source_url": "https://meditech-ai.example.com/blog/scaling-annotation", "raw_excerpt": "We are evaluating annotation vendors to support our Q4 roadmap", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                    {"epistemic_category": "potential_opportunity", "claim_text": "Potential fit for NextGen's nurse-supervised medical AI annotators", "source_url": "https://meditech-ai.example.com/careers", "raw_excerpt": "ML Engineers to scale our radiology AI platform", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                    {"epistemic_category": "recommendation", "claim_text": "Request intro to VP of AI via mutual connection; send capability deck", "source_url": "https://meditech-ai.example.com/about/leadership", "raw_excerpt": "Dr. Sarah Chen, VP of AI", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                ],
                "contacts": [
                    {"full_name": "Partnerships Team", "role_title": "Partnerships", "email_or_profile_url": "partnerships@meditech-ai.example.com", "contact_type": "corporate_generic", "source_url": "https://meditech-ai.example.com/contact", "compliance_note": "Publicly listed on company contact page", "verified_at_utc": "2025-01-15T10:30:00Z"},
                    {"full_name": "Dr. Sarah Chen", "role_title": "VP of AI", "email_or_profile_url": "https://linkedin.com/in/sarahchen-ai", "contact_type": "decision_maker_public", "source_url": "https://meditech-ai.example.com/about/leadership", "compliance_note": "Publicly listed on company leadership page with LinkedIn link", "verified_at_utc": "2025-01-15T10:30:00Z"},
                ],
            },
            {
                "name": "HealthData Annotation Labs",
                "website_url": "https://healthdata-annotation.example.com",
                "domain": "healthdata-annotation.example.com",
                "country": "UK",
                "description_verified": "HealthData Annotation Labs provides specialized medical data labeling services. Their services page mentions capacity constraints and interest in strategic partnerships.",
                "hiring_signals_summary": "Services page mentions 'partner network expansion'; careers page shows 3 QA lead roles.",
                "outsourced_fit_reasoning": "Already in annotation space but seeking partners for overflow/specialized work; could be channel partner or client.",
                "recommended_nextgen_division": "managed_remote_workforce",
                "lead_score_breakdown": {"evidence_strength": 20, "commercial_value": 25, "accessibility": 18, "feasibility": 15},
                "evidence_items": [
                    {"epistemic_category": "verified_fact", "claim_text": "HealthData Annotation Labs lists 3 QA Lead positions", "source_url": "https://healthdata-annotation.example.com/careers", "raw_excerpt": "Hiring 3 QA Leads for medical annotation projects", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                    {"epistemic_category": "verified_fact", "claim_text": "Services page mentions partner network expansion", "source_url": "https://healthdata-annotation.example.com/services", "raw_excerpt": "Expanding our partner network for specialized annotation", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                    {"epistemic_category": "evidence_based_interpretation", "claim_text": "Company may need overflow annotation capacity or specialized medical annotators", "source_url": "https://healthdata-annotation.example.com/services", "raw_excerpt": "Expanding our partner network for specialized annotation", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                    {"epistemic_category": "potential_opportunity", "claim_text": "Could engage as both client (overflow) and channel partner", "source_url": "https://healthdata-annotation.example.com/services", "raw_excerpt": "Partner network expansion", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                    {"epistemic_category": "recommendation", "claim_text": "Propose pilot project for specialized medical annotation overflow", "source_url": "https://healthdata-annotation.example.com/contact", "raw_excerpt": "partnerships@healthdata-annotation.example.com", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                ],
                "contacts": [
                    {"full_name": "Partnerships Team", "role_title": "Partnerships", "email_or_profile_url": "partnerships@healthdata-annotation.example.com", "contact_type": "corporate_generic", "source_url": "https://healthdata-annotation.example.com/contact", "compliance_note": "Publicly listed on company contact page", "verified_at_utc": "2025-01-15T10:30:00Z"},
                ],
            },
            {
                "name": "GlobalHealth Systems",
                "website_url": "https://globalhealth-systems.example.com",
                "domain": "globalhealth-systems.example.com",
                "country": "Australia",
                "description_verified": "GlobalHealth Systems operates a network of aged-care facilities. Their digital transformation page mentions workflow automation needs and custom portal development.",
                "hiring_signals_summary": "Digital transformation page lists automation priorities; no current tech hiring but RFP mentioned for patient portal.",
                "outsourced_fit_reasoning": "Healthcare institution needing custom tech services (portal, automation) - fits Hospital & Institutional Tech Services division.",
                "recommended_nextgen_division": "hospital_tech_services",
                "lead_score_breakdown": {"evidence_strength": 22, "commercial_value": 26, "accessibility": 12, "feasibility": 19},
                "evidence_items": [
                    {"epistemic_category": "verified_fact", "claim_text": "GlobalHealth Systems digital transformation page outlines workflow automation priorities", "source_url": "https://globalhealth-systems.example.com/digital-transformation", "raw_excerpt": "Priority: Automate patient intake, medication tracking, and compliance reporting", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                    {"epistemic_category": "verified_fact", "claim_text": "RFP published for custom patient portal development", "source_url": "https://globalhealth-systems.example.com/procurement", "raw_excerpt": "RFP-2024-012: Patient Portal Development", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                    {"epistemic_category": "evidence_based_interpretation", "claim_text": "Organization has budget and authority for custom healthcare web development", "source_url": "https://globalhealth-systems.example.com/procurement", "raw_excerpt": "RFP-2024-012: Patient Portal Development", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                    {"epistemic_category": "potential_opportunity", "claim_text": "Strong fit for NextGen's hospital tech services (custom web, automation, AI agents)", "source_url": "https://globalhealth-systems.example.com/digital-transformation", "raw_excerpt": "Automate patient intake, medication tracking, and compliance reporting", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                    {"epistemic_category": "recommendation", "claim_text": "Download RFP; prepare proposal for patient portal + workflow automation", "source_url": "https://globalhealth-systems.example.com/procurement", "raw_excerpt": "RFP-2024-012: Patient Portal Development", "retrieved_at_utc": "2025-01-15T10:30:00Z"},
                ],
                "contacts": [
                    {"full_name": "Procurement Office", "role_title": "Procurement", "email_or_profile_url": "procurement@globalhealth-systems.example.com", "contact_type": "corporate_generic", "source_url": "https://globalhealth-systems.example.com/procurement", "compliance_note": "Publicly listed on procurement/RFP page", "verified_at_utc": "2025-01-15T10:30:00Z"},
                    {"full_name": "James Mitchell", "role_title": "CIO", "email_or_profile_url": "https://linkedin.com/in/jamesmitchell-cio", "contact_type": "decision_maker_public", "source_url": "https://globalhealth-systems.example.com/about/leadership", "compliance_note": "Publicly listed on leadership page", "verified_at_utc": "2025-01-15T10:30:00Z"},
                ],
            },
        ]
    
    async def search_web(self, query: str, max_results: int = 10, **kwargs) -> list[dict[str, Any]]:
        """Return sample search results. In offline mode, queries are acknowledged but results are fixed samples."""
        # Log that query was received (for audit trail)
        print(f"[OfflineSearchTool] Received query: {query[:100]}")
        
        # Return fixed sample data (offline mode cannot execute real searches)
        # Note: Custom queries are acknowledged but cannot change offline results
        return [
            {"url": "https://meditech-ai.example.com", "title": "MediTech AI Solutions - Healthcare AI", "content": "Leading healthcare AI company...", "score": 0.95},
            {"url": "https://healthdata-annotation.example.com", "title": "HealthData Annotation Labs", "content": "Specialized medical data labeling...", "score": 0.90},
            {"url": "https://globalhealth-systems.example.com", "title": "GlobalHealth Systems - Aged Care", "content": "Network of aged-care facilities...", "score": 0.88},
        ][:max_results]
    
    async def extract_page_content(self, url: str) -> Optional[str]:
        # Return realistic content for sample organizations in offline mode
        sample_content = {
            "https://meditech-ai.example.com": "MediTech AI Solutions develops AI-powered clinical decision support tools for hospitals. Our platform uses deep learning to assist radiologists in detecting anomalies. We are hiring 5 ML Engineers to scale our radiology AI platform. We are evaluating annotation vendors to support our Q4 roadmap. Dr. Sarah Chen, VP of AI.",
            "https://meditech-ai.example.com/careers": "We're hiring 5 ML Engineers to scale our radiology AI platform. Join our team building the future of medical AI.",
            "https://meditech-ai.example.com/about": "Dr. Sarah Chen, VP of AI, leads our research team. MediTech AI Solutions is committed to advancing healthcare through AI.",
            "https://healthdata-annotation.example.com": "HealthData Annotation Labs provides specialized medical data labeling services. Our services page mentions partner network expansion. Hiring 3 QA Leads for medical annotation projects. Expanding our partner network for specialized annotation.",
            "https://healthdata-annotation.example.com/services": "Expanding our partner network for specialized annotation. We provide high-quality medical data labeling for AI training.",
            "https://globalhealth-systems.example.com": "GlobalHealth Systems operates a network of aged-care facilities. Our digital transformation page outlines workflow automation priorities. Priority: Automate patient intake, medication tracking, and compliance reporting. RFP published for custom patient portal development.",
            "https://globalhealth-systems.example.com/digital-transformation": "Priority: Automate patient intake, medication tracking, and compliance reporting. We are investing in AI-driven workflow automation.",
            "https://globalhealth-systems.example.com/procurement": "RFP-2024-012: Patient Portal Development. Procurement office contact: procurement@globalhealth-systems.example.com",
        }
        return sample_content.get(url, "Sample page content for offline mode with sufficient length to pass filtering checks.")
    
    async def generate_search_queries(self, mission_track: str, target_geographies: list[str], custom_focus: str = "", max_queries: int = 8) -> list[str]:
        return [
            f"healthcare AI company careers {' OR '.join(target_geographies)}",
            f"medical annotation outsourcing {' OR '.join(target_geographies)}",
            f"hospital digital transformation automation {' OR '.join(target_geographies)}",
        ]
    
    async def analyze_organization(self, org_name: str, website_url: str, mission_track: str, target_geographies: list[str], custom_focus: str = "") -> dict[str, Any]:
        for org in self.sample_organizations:
            if org["name"].lower() in org_name.lower() or org_name.lower() in org["name"].lower():
                return org
        # Return first sample as fallback
        return self.sample_organizations[0]
    
    async def find_decision_makers(self, org_name: str, website_url: str, domain: str) -> list[dict[str, Any]]:
        for org in self.sample_organizations:
            if org["name"].lower() in org_name.lower() or org_name.lower() in org["name"].lower():
                return org.get("contacts", [])
        return self.sample_organizations[0].get("contacts", [])
    
    async def draft_outreach(self, org_name: str, org_description: str, evidence_summary: str, matched_division: str, contacts: list[dict[str, Any]], mission_track: str) -> dict[str, Any]:
        from prompts.identity import get_nextgen_divisions, get_compliance_footer
        divisions = get_nextgen_divisions()
        division_info = divisions.get(matched_division, divisions["managed_remote_workforce"])
        footer = get_compliance_footer()
        
        return {
            "email": {
                "subject_line": f"Partnership: {division_info['name']} for {org_name}",
                "body_text": f"Dear {contacts[0]['full_name'] if contacts else 'Partnerships Team'},\n\nI've been following {org_name}'s work in {mission_track.replace('_', ' ')} and noted your {evidence_summary[:100]}.\n\nNextGen HealthTech Academy (Zimbabwe) provides {division_info['name'].lower()} — specifically {', '.join(division_info['offerings'][:3])}.\n\nGiven your current priorities, I believe we could support your {mission_track.replace('_', ' ')} initiatives with a managed team of specialists.\n\nOpen to a brief call to explore fit?\n\nBest regards,\nNextGen HealthTech Academy Team\n\n{footer}",
                "recipient_label": contacts[0]["full_name"] if contacts else "Partnerships Team",
            },
            "linkedin": {
                "body_text": f"Hi {contacts[0]['full_name'] if contacts else 'there'}, noticed {org_name}'s work in {mission_track.replace('_', ' ')}. NextGen HealthTech Academy provides managed {division_info['name'].lower()} — could be relevant for your current initiatives. Open to connect?",
                "recipient_label": contacts[0]["full_name"] if contacts else "Partnerships Team",
            },
            "compliance_footer": footer,
        }
    
    async def draft_followup(self, org_name: str, previous_outreach: str, days_since: int, evidence_summary: str) -> dict[str, Any]:
        return {
            "recommended_strategy": "Value-add follow-up with new insight",
            "draft_followup_text": f"Following up on my previous note about {org_name}. Since we last spoke, we've helped similar organizations with [relevant capability]. Happy to share a brief case study if useful.",
        }


def create_search_tool(gemini_api_key: Optional[str], tavily_api_key: Optional[str], live_mode: bool = True) -> SearchTool | OfflineSearchTool:
    """Factory to create appropriate search tool based on mode and credentials."""
    if live_mode and gemini_api_key and tavily_api_key:
        return SearchTool(gemini_api_key, tavily_api_key)
    return OfflineSearchTool()