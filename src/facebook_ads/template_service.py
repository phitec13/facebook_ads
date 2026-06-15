"""Conservative PitBoss campaign draft templates."""

from __future__ import annotations

import re
from dataclasses import asdict
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from facebook_ads.contracts import CampaignPlanInput, TemplateContent


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "pitboss-campaign"


class CampaignTemplateService:
    """Generates B2B PitBoss campaign drafts from predefined templates."""

    def __init__(self) -> None:
        self.templates: dict[str, TemplateContent] = {
            "b2b_operator_lead_gen": TemplateContent(
                key="b2b_operator_lead_gen",
                name="PitBoss B2B casino operator lead generation",
                default_objective="OUTCOME_TRAFFIC",
                primary_texts=(
                    "PitBoss connects local acquisition, Messenger capture, and player lifecycle follow-up for casino teams.",
                    "Thread Labs Growth and ThreadPilot help casino operators turn local interest into measurable guest engagement.",
                    "See how PitBoss supports acquisition, Messenger capture, player segmentation, and reactivation campaigns.",
                ),
                headlines=("Casino Growth System", "Acquire and Retain Players", "PitBoss for Operators"),
                descriptions=(
                    "Built for compliant campaign drafts and human approval workflows.",
                    "Connect acquisition, Messenger, and player lifecycle segmentation.",
                ),
                cta="LEARN_MORE",
            )
        }

    def template_options(self) -> list[dict[str, str]]:
        return [{"key": key, "name": template.name} for key, template in self.templates.items()]

    def get_template(self, key: str) -> TemplateContent:
        try:
            return self.templates[key]
        except KeyError as exc:
            raise ValueError(f"Unknown PitBoss template: {key}") from exc

    def generate_plan(self, data: CampaignPlanInput) -> dict:
        template = self.get_template(data.template_key)
        objective = data.campaign_objective or template.default_objective
        location = data.location_name or data.casino_location
        campaign_slug = _slugify(f"{data.client_name}-{data.offer_type}-{template.key}")
        campaign_name = f"PitBoss | {data.client_name} | {template.name} | {data.start_date:%Y%m%d}"
        ad_set_name = f"{campaign_name} | {data.target_radius_miles}mi local"

        primary_texts = [text.format(client=data.client_name, location=location) for text in template.primary_texts]
        headlines = [headline.format(client=data.client_name, location=location) for headline in template.headlines]
        descriptions = [
            description.format(client=data.client_name, location=location) for description in template.descriptions
        ]

        ads = []
        for index, primary_text in enumerate(primary_texts, start=1):
            variant = f"v{index}"
            ads.append(
                {
                    "name": f"{campaign_name} | {variant}",
                    "variant": variant,
                    "primary_text": primary_text,
                    "headline": headlines[(index - 1) % len(headlines)],
                    "description": descriptions[(index - 1) % len(descriptions)],
                    "cta": template.cta,
                    "utm_url": self.apply_utm(data.landing_page_url, campaign_slug=campaign_slug, ad_variant=variant),
                }
            )

        targeting = {
            "geo_locations": {
                "custom_locations": [
                    {
                        "address_string": data.casino_location,
                        "radius": data.target_radius_miles,
                        "distance_unit": "mile",
                    }
                ]
            },
            "age_min": 21,
            "targeting_assumptions": [
                "Local radius targeting must be confirmed by an admin before push.",
                "Age targeting is set to 21+ for casino/gaming safety.",
                "Interest and custom audience assumptions require local legal review before launch.",
            ],
            "segments": ["VIP", "Active", "Warm", "Dormant"],
        }
        budget_cap = data.budget_cap_cents or data.daily_budget_cents
        spend_guardrail = data.account_daily_spend_guardrail_cents or max(data.daily_budget_cents, budget_cap)

        return {
            "campaign_name": campaign_name,
            "ad_set_name": ad_set_name,
            "ad_names": [ad["name"] for ad in ads],
            "objective": objective,
            "budget": {
                "daily_budget_cents": data.daily_budget_cents,
                "budget_cap_cents": budget_cap,
                "account_daily_spend_guardrail_cents": spend_guardrail,
            },
            "targeting": targeting,
            "placements": ["facebook_feeds", "instagram_feeds", "messenger_inbox"],
            "copy": primary_texts,
            "headlines": headlines,
            "descriptions": descriptions,
            "cta": template.cta,
            "utm_parameters": {
                "utm_source": "meta",
                "utm_medium": "paid_social",
                "utm_campaign": campaign_slug,
                "utm_content": "<ad_variant>",
            },
            "ads": ads,
            "template": asdict(template),
            "start_date": data.start_date.isoformat(),
            "end_date": data.end_date.isoformat(),
            "landing_page_url": data.landing_page_url,
            "messenger_page_destination": data.messenger_page_destination,
            "compliance_category": data.compliance_category,
            "compliance_checklist": self.default_compliance_checklist(),
        }

    @staticmethod
    def apply_utm(url: str, *, campaign_slug: str, ad_variant: str) -> str:
        parsed = urlparse(url)
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        query.update(
            {
                "utm_source": "meta",
                "utm_medium": "paid_social",
                "utm_campaign": campaign_slug,
                "utm_content": ad_variant,
            }
        )
        return urlunparse(parsed._replace(query=urlencode(query)))

    @staticmethod
    def default_compliance_checklist() -> dict[str, bool]:
        return {
            "location_targeting_confirmed": False,
            "age_targeting_confirmed": False,
            "landing_page_reviewed": False,
            "offer_reviewed": False,
            "gambling_gaming_authorization_reviewed_if_applicable": False,
            "responsible_gaming_legal_disclosure_reviewed_if_applicable": False,
        }

