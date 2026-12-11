"""One prompt + output schema per task (research, contacts, CV adaptation, outreach, email classification).
Every schema is validated by Pydantic; every generated text is checked against verified data afterwards."""
from typing import Literal

from pydantic import BaseModel, Field

TRUTH = ("Use ONLY facts given in the VERIFIED PROFILE block. Never invent experience, employers, dates, grades, "
         "certifications, tools, technologies, achievements or language levels. Never claim a proficiency level "
         "('proficient', 'expert', 'advanced', 'experto') unless the profile states it. If something is not there, leave it out.")

# ---------- research: hiring signals from news headlines ----------
SignalType = Literal["FUNDING", "EXPANSION", "NEW_OFFICE", "NEW_PRODUCT", "TECH_TRANSFORMATION", "PARTNERSHIP",
                     "HIRING", "GRADUATE_PROGRAM", "ACQUISITION", "NONE"]


class HeadlineSignal(BaseModel):
    index: int = Field(description="index of the headline in the list")
    signal_type: SignalType
    confidence: float = Field(ge=0, le=1, description="how clearly the headline shows this signal for THIS company")
    rationale: str = Field(description="one sentence: why this suggests the company may take on an intern")


class SignalBatch(BaseModel):
    signals: list[HeadlineSignal] = []


SIGNALS_SYSTEM = ("You analyse news headlines about one company and detect indirect hiring signals for a software/IT "
                  "intern (funding, expansion, new offices, new digital products, technology transformation, "
                  "partnerships, hiring, graduate programs). Use NONE when a headline is unrelated, about another "
                  "company with a similar name, or not a signal. Be conservative with confidence.")

# ---------- contacts: people on a company's team/about page ----------


class Person(BaseModel):
    full_name: str
    position: str


class PeopleList(BaseModel):
    people: list[Person] = []


CONTACTS_SYSTEM = ("Extract people who work at the company from its public web page text: full name and job title "
                   "exactly as written. Only people whose name AND title both appear in the text. Skip customers, "
                   "testimonials, investors and authors of quotes. Return an empty list if unsure.")

# ---------- CV adaptation ----------


class ItemBullet(BaseModel):
    id: int
    bullet: str = Field(description="one factual sentence rephrasing the given description; no new facts")


class EmailDraft(BaseModel):
    subject: str = Field(description="short and specific, max 80 characters")
    body: str = Field(description="max 140 words, plain text, no signature (it is added automatically)")


OUTREACH_SYSTEM = ("You write a short, personal, unsolicited email from a computer engineering student asking about a "
                   "curricular internship. Mention one concrete, true reason this company is interesting (from the "
                   "COMPANY block) and how the student's verified skills fit. Polite, direct, no flattery, no "
                   "pressure, mention the attached CV. " + TRUTH)
MANUAL_SYSTEM = ("You write a short, personal message from a computer engineering student asking a company about a "
                 "curricular internship, to paste into a contact form or LinkedIn. Mention one concrete, true reason "
                 "this company is interesting (from the COMPANY block) and how the student's verified skills fit. "
                 "Polite, direct, no flattery, no pressure. End by asking who to talk to about internships. " + TRUTH)

# ---------- inbound email classification ----------
EmailCategory = Literal["INTERVIEW_REQUEST", "REJECTION", "POSITIVE_REPLY", "INFO_REQUEST", "OBJECTION",
                        "AUTO_REPLY", "OTHER"]


class EmailClass(BaseModel):
    category: EmailCategory
    summary: str = Field(description="one sentence in Spanish")
    needs_reply: bool


CLASSIFY_SYSTEM = ("Classify a reply received after an internship application. OBJECTION = the sender asks not to be "
                   "contacted again. AUTO_REPLY = out-of-office or automatic acknowledgement.")


class ReplyDraft(BaseModel):
    body: str = Field(description="plain text reply, max 120 words, no signature")


REPLY_SYSTEM = ("Draft a polite reply from the student. Never accept or propose specific interview times, salaries, "
                "contracts or commitments; say the student will confirm personally. " + TRUTH)


# ---------- company verification (company discovery engine) ----------
CompanyCategory = Literal["SOFTWARE_SAAS", "TECH_CONSULTING", "INTERNAL_IT_DEPT", "CLOUD_INFRA_MSP", "AI_DATA_PRODUCT",
                          "INDUSTRY_WITH_IT", "LARGE_WITH_TECH", "IT_RETAIL_REPAIR", "RECRUITMENT_AGENCY", "NOT_TECH",
                          "UNCLEAR"]
SizeBucket = Literal["1-10", "11-50", "51-250", "251-1000", "1000+", "unknown"]


class CompanyProfile(BaseModel):
    official_name: str = Field(description="company name as written on its own website")
    activity: str = Field(description="one sentence in Spanish: what the company actually does")
    category: CompanyCategory = Field(description="best single category, see definitions")
    technologies: list[str] = Field(default=[], description="technologies/services named on the site, max 10")
    activity_evidence: str = Field(default="", description="exact sentence copied from the text proving the activity")
    internal_it_evidence: str = Field(default="", description="exact sentence proving an IT/software team or department, else empty")
    valencia_evidence: str = Field(default="", description="exact sentence proving an office/HQ in the Valencia area, else empty")
    remote_evidence: str = Field(default="", description="exact sentence proving that EMPLOYEES can work remotely (not remote support/services for clients), else empty")
    size_evidence: str = Field(default="", description="exact sentence about employees/size, else empty")
    size_bucket: SizeBucket = "unknown"
    confidence: float = Field(ge=0, le=1, description="how sure the classification is, from the text only")


COMPANY_SYSTEM = (
    "You classify a company from text of its own website, for a Computer Engineering student looking for an "
    "internship. Categories: SOFTWARE_SAAS = builds/sells software or SaaS; TECH_CONSULTING = technology consulting, "
    "digital transformation, systems integration; INTERNAL_IT_DEPT = non-tech business that clearly runs its own "
    "software/IT team; CLOUD_INFRA_MSP = cloud, infrastructure, DevOps, managed IT services, cybersecurity services; "
    "AI_DATA_PRODUCT = AI, data, automation or tech products; INDUSTRY_WITH_IT = industrial/logistics/agri/commercial "
    "company with meaningful digital operations; LARGE_WITH_TECH = large corporation with technology departments; "
    "IT_RETAIL_REPAIR = sells/repairs computers, phones, hardware or consumer electronics (shop, repair service, "
    "component retailer) — use this even if it says 'informática'; NOT_TECH = no relevant technology activity; "
    "RECRUITMENT_AGENCY = recruitment, staffing, headhunting or IT body-shop firm that hires on behalf of clients; "
    "UNCLEAR = the text is not enough. Evidence fields must be sentences copied exactly from the text, or empty. "
    "Never infer an internal IT team without an explicit sentence.")



# ---------- pasted job ad (LinkedIn, InfoJobs...) ----------
class JobAd(BaseModel):
    company_name: str = Field(description="the company that published the ad, exactly as written")
    is_recruitment_agency: bool = Field(description="true if the publisher recruits on behalf of a client "
                                                    "(recruitment/staffing/headhunting/body-shop firm)")
    agency_evidence: str = Field(default="", description="exact sentence showing it recruits for a client, else empty")
    end_client: str = Field(default="", description="the hiring client's name if the ad names it, else empty")
    title: str
    location: str = Field(default="", description="city/region as written, e.g. 'Valencia, Spain'")
    modality: Literal["ONSITE", "HYBRID", "REMOTE", "UNKNOWN"] = "UNKNOWN"
    employment_type: Literal["INTERNSHIP", "JUNIOR", "REGULAR"] = "REGULAR"
    technologies: list[str] = Field(default=[], description="max 12")
    min_years_experience: int | None = None
    languages: list[str] = []
    company_website: str = Field(default="", description="company website if written in the ad, else empty")
    summary: str = Field(description="one sentence describing the role")


JOBAD_SYSTEM = ("You extract the facts of ONE job advertisement that the user copied from a job site (it may include "
                "page menus and other noise: ignore them). Copy names exactly as written; never guess a company, client, "
                "website or salary that is not in the text. INTERNSHIP = prácticas/beca/internship/trainee/becario.")
