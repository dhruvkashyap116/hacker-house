from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, field_validator, model_validator
from typing import List
import json
import os
import re
import logging
from openai import OpenAI
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("scheme-matcher")

load_dotenv()

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(
    title="YojanaSetu AI — Scheme Matcher",
    description="Find and explain government schemes using AI.",
    version="1.0.0",
)

# ---------------------------------------------------------------------------
# CORS — restrict to localhost only (safe for local MVP demos)
# Note: allow_credentials=True cannot be combined with allow_origins=["*"]
#       per the CORS spec; always specify exact origins when using credentials.
# ---------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:3000",   # in case a dev server is used
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

# ---------------------------------------------------------------------------
# Load schemes database once at startup
# ---------------------------------------------------------------------------
SCHEMES_PATH = os.path.join(os.path.dirname(__file__), "data", "schemes.json")
try:
    with open(SCHEMES_PATH, "r", encoding="utf-8") as f:
        SCHEMES_DB: list[dict] = json.load(f)
    # Build a fast-lookup set of valid IDs
    VALID_SCHEME_IDS: set[str] = {s["id"] for s in SCHEMES_DB}
    logger.info(f"Loaded {len(SCHEMES_DB)} schemes from database.")
except Exception as e:
    logger.error(f"Error loading schemes.json: {e}")
    SCHEMES_DB = []
    VALID_SCHEME_IDS = set()

# ---------------------------------------------------------------------------
# Whitelisted input enums (prevents arbitrary string injection)
# ---------------------------------------------------------------------------
ALLOWED_ROLES = {"Student", "Farmer", "Woman", "Entrepreneur", "Senior Citizen", "General"}
ALLOWED_GENDERS = {"Male", "Female", "Any"}
# All 28 States
ALLOWED_STATES = {
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh",
    "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka",
    "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram",
    "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu",
    "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
    # All 8 Union Territories
    "Andaman and Nicobar Islands", "Chandigarh", "Dadra and Nagar Haveli and Daman and Diu",
    "Delhi", "Jammu and Kashmir", "Ladakh", "Lakshadweep", "Puducherry",
}
SCHEME_ID_PATTERN = re.compile(r'^[a-z0-9\-]{2,50}$')

# ---------------------------------------------------------------------------
# Pydantic input models with strict validation
# ---------------------------------------------------------------------------
class UserProfile(BaseModel):
    role:   str
    age:    int
    gender: str
    income: float
    state:  str

    @field_validator("age")
    @classmethod
    def validate_age(cls, v: int) -> int:
        if not (1 <= v <= 120):
            raise ValueError("age must be between 1 and 120")
        return v

    @field_validator("income")
    @classmethod
    def validate_income(cls, v: float) -> float:
        if not (0 <= v <= 10_000_000):
            raise ValueError("income must be between 0 and 10,000,000")
        return v

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        if v not in ALLOWED_ROLES:
            raise ValueError(f"role must be one of {sorted(ALLOWED_ROLES)}")
        return v

    @field_validator("gender")
    @classmethod
    def validate_gender(cls, v: str) -> str:
        if v not in ALLOWED_GENDERS:
            raise ValueError(f"gender must be one of {sorted(ALLOWED_GENDERS)}")
        return v

    @field_validator("state")
    @classmethod
    def validate_state(cls, v: str) -> str:
        if v not in ALLOWED_STATES:
            raise ValueError(f"state '{v}' is not a recognised Indian state/UT")
        return v


class ExplainRequest(BaseModel):
    profile:    UserProfile
    scheme_ids: List[str]

    @field_validator("scheme_ids")
    @classmethod
    def validate_scheme_ids(cls, ids: list[str]) -> list[str]:
        if len(ids) > 10:
            raise ValueError("Maximum 10 scheme_ids per request")
        for sid in ids:
            if not SCHEME_ID_PATTERN.match(sid):
                raise ValueError(f"Invalid scheme_id format: '{sid}'")
        # Silently drop IDs that don't exist in the DB (no info leak)
        return [sid for sid in ids if sid in VALID_SCHEME_IDS]


# ---------------------------------------------------------------------------
# OpenAI client — instantiated once, reused across requests
# ---------------------------------------------------------------------------
_openai_client: OpenAI | None = None

def get_openai_client() -> OpenAI | None:
    global _openai_client
    if _openai_client is not None:
        return _openai_client
    key = os.environ.get("OPENAI_API_KEY", "")
    if key and not key.startswith("your-"):
        _openai_client = OpenAI(api_key=key)
        return _openai_client
    return None

# Detailed simulated explanations for all 30 schemes
MOCK_EXPLANATIONS = {
    "pm-kisan": {
        "en": "As a <strong>Farmer</strong>, you qualify for <strong>PM Kisan Samman Nidhi</strong>. You will receive <strong>₹6,000 per year</strong> in three direct bank transfers of ₹2,000. <br><br><strong>How to Apply:</strong> Visit the official portal <a href='https://pmkisan.gov.in/' target='_blank'>pmkisan.gov.in</a> and click on 'New Farmer Registration'. Upload your Aadhaar, bank passbook, and land ownership papers (Jamabandi/Khatauni).",
        "hi": "एक <strong>किसान</strong> के रूप में, आप <strong>पीएम किसान सम्मान निधि</strong> के लिए पात्र हैं। आपको ₹2,000 की तीन सीधी बैंक किस्तों में <strong>₹6,000 प्रति वर्ष</strong> प्राप्त होंगे। <br><br><strong>आवेदन कैसे करें:</strong> आधिकारिक पोर्टल <a href='https://pmkisan.gov.in/' target='_blank'>pmkisan.gov.in</a> पर जाएं और 'New Farmer Registration' पर क्लिक करें। अपना आधार, बैंक पासबुक और भूमि स्वामित्व दस्तावेज (जमाबंदी/खतौनी) अपलोड करें।"
    },
    "pm-awas-gramin": {
        "en": "Since you are a <strong>Farmer/Rural citizen</strong> and your annual income is under ₹3 Lakhs, you qualify for <strong>PMAY-Gramin</strong>. You will receive financial assistance of <strong>₹1.2 Lakh (Plains) to ₹1.3 Lakh (Hilly areas)</strong> for building a pucca house. <br><br><strong>How to Apply:</strong> Beneficiaries are identified based on SECC data. Contact your local Gram Panchayat or Block Development Officer (BDO) to check your name in the list or register.",
        "hi": "चूंकि आप एक <strong>किसान/ग्रामीण नागरिक</strong> हैं और आपकी वार्षिक आय ₹3 लाख से कम है, आप <strong>पीएमएवाई-ग्रामीण</strong> के लिए पात्र हैं। पक्के मकान के निर्माण के लिए आपको <strong>₹1.2 लाख (मैदानी) से ₹1.3 लाख (पहाड़ी क्षेत्र)</strong> की वित्तीय सहायता मिलेगी। <br><br><strong>आवेदन कैसे करें:</strong> लाभार्थियों की पहचान एसईसीसी डेटा के आधार पर की जाती है। सूची में अपना नाम जांचने या पंजीकरण करने के लिए अपनी स्थानीय ग्राम पंचायत या ब्लॉक विकास अधिकारी (बीडीओ) से संपर्क करें।"
    },
    "pm-vishwakarma": {
        "en": "As an artisan or entrepreneur, you qualify for the <strong>PM Vishwakarma Scheme</strong>. Benefits include a <strong>₹500/day skill training stipend</strong>, a <strong>₹15,000 toolkit incentive</strong>, and <strong>collateral-free loans up to ₹3 Lakhs</strong> at a subsidized 5% interest rate. <br><br><strong>How to Apply:</strong> Register at your nearest Common Service Centre (CSC) or online at <a href='https://pmvishwakarma.gov.in/' target='_blank'>pmvishwakarma.gov.in</a> using your Aadhaar card and biometric verification.",
        "hi": "एक शिल्पकार या उद्यमी के रूप में, आप <strong>पीएम विश्वकर्मा योजना</strong> के लिए पात्र हैं। लाभों में <strong>₹500/दिन प्रशिक्षण वजीफा</strong>, <strong>₹15,000 टूलकिट प्रोत्साहन</strong> और 5% रियायती ब्याज दर पर <strong>₹3 लाख तक का बिना गारंटी ऋण</strong> शामिल है। <br><br><strong>आवेदन कैसे करें:</strong> अपने आधार कार्ड और बायोमेट्रिक सत्यापन का उपयोग करके अपने नजदीकी कॉमन सर्विस सेंटर (सीएससी) में या ऑनलाइन <a href='https://pmvishwakarma.gov.in/' target='_blank'>pmvishwakarma.gov.in</a> पर पंजीकरण करें।"
    },
    "post-matric-sc": {
        "en": "As a <strong>Student</strong> (under 30) with an annual family income below ₹2.5 Lakhs, you qualify for the <strong>Post Matric SC Scholarship</strong>. You receive <strong>full tuition fee reimbursement</strong> and an additional maintenance allowance up to ₹13,500 per year. <br><br><strong>How to Apply:</strong> Register on the National Scholarship Portal (NSP) at <a href='https://scholarships.gov.in/' target='_blank'>scholarships.gov.in</a>. Submit your SC Caste certificate, Income certificate, marksheet, and college fee receipt.",
        "hi": "₹2.5 लाख से कम वार्षिक पारिवारिक आय वाले <strong>छात्र</strong> (30 वर्ष से कम) के रूप में, आप <strong>पोस्ट मैट्रिक एससी छात्रवृत्ति</strong> के लिए पात्र हैं। आपको <strong>पूर्ण शिक्षण शुल्क प्रतिपूर्ति</strong> और प्रति वर्ष ₹13,500 तक का रखरखाव भत्ता मिलता है। <br><br><strong>आवेदन कैसे करें:</strong> राष्ट्रीय छात्रवृत्ति पोर्टल (NSP) <a href='https://scholarships.gov.in/' target='_blank'>scholarships.gov.in</a> पर पंजीकरण करें। अपना अनुसूचित जाति प्रमाण पत्र, आय प्रमाण पत्र, अंकतालिका और कॉलेज शुल्क रसीद जमा करें।"
    },
    "ayushman-bharat": {
        "en": "You qualify for <strong>Ayushman Bharat (PM-JAY)</strong>, which provides <strong>₹5 Lakhs cashless health cover</strong> per family per year for secondary and tertiary hospitalizations. <br><br><strong>How to Apply:</strong> Check if your family is listed at <a href='https://pmjay.gov.in/' target='_blank'>pmjay.gov.in</a>. If listed, visit the nearest empaneled hospital or Common Service Centre (CSC) with your Aadhaar and Ration Card to generate your Golden Card.",
        "hi": "आप <strong>आयुष्मान भारत (PM-JAY)</strong> के लिए पात्र हैं, जो माध्यमिक और तृतीयक अस्पताल में भर्ती होने के लिए प्रति परिवार प्रति वर्ष <strong>₹5 लाख का कैशलेस स्वास्थ्य कवर</strong> प्रदान करता है। <br><br><strong>आवेदन कैसे करें:</strong> जांचें कि आपका परिवार <a href='https://pmjay.gov.in/' target='_blank'>pmjay.gov.in</a> पर सूचीबद्ध है या नहीं। यदि सूचीबद्ध है, तो अपना गोल्डन कार्ड बनाने के लिए अपने आधार और राशन कार्ड के साथ निकटतम सूचीबद्ध अस्पताल या कॉमन सर्विस सेंटर (सीएससी) पर जाएं।"
    },
    "pm-mudra": {
        "en": "As an <strong>Entrepreneur</strong> (aged 18-65), you qualify for <strong>Pradhan Mantri Mudra Yojana (PMMY)</strong> to secure collateral-free business loans up to <strong>₹10 Lakhs</strong>. <br><br><strong>How to Apply:</strong> Choose your loan tier: Shishu (up to ₹50k), Kishor (up to ₹5L), or Tarun (up to ₹10L). Apply online via the Udyamimitra portal or visit any public/private sector bank with a business plan.",
        "hi": "एक <strong>उद्यमी</strong> (18-65 वर्ष) के रूप में, आप बिना किसी गारंटी के <strong>₹10 लाख</strong> तक का व्यावसायिक ऋण सुरक्षित करने के लिए <strong>प्रधानमंत्री मुद्रा योजना (PMMY)</strong> के लिए पात्र हैं। <br><br><strong>आवेदन कैसे करें:</strong> अपना ऋण स्तर चुनें: शिशु (₹50k तक), किशोर (₹5L तक), या तरुण (₹10L तक)। उद्यमीमित्र पोर्टल के माध्यम से ऑनलाइन आवेदन करें या अपने बिजनेस प्लान के साथ किसी भी सरकारी/निजी बैंक में जाएं।"
    },
    "sukanya-samriddhi": {
        "en": "As the parent of a <strong>girl child</strong> under 10 years, you qualify to open a <strong>Sukanya Samriddhi Yojana (SSY)</strong> account. It features a high <strong>8.2% tax-free interest rate</strong> and EEE tax benefits. <br><br><strong>How to Apply:</strong> Visit any Post Office or commercial bank branch. Submit the girl child's Birth Certificate along with the parent/guardian's Aadhaar, PAN card, and identity proofs.",
        "hi": "10 वर्ष से कम उम्र की <strong>बालिका</strong> के माता-पिता के रूप में, आप <strong>सुकन्या समृद्धि योजना (SSY)</strong> खाता खोलने के लिए पात्र हैं। इसमें <strong>8.2% की उच्च कर-मुक्त ब्याज दर</strong> और ईईई कर लाभ शामिल हैं। <br><br><strong>आवेदन कैसे करें:</strong> किसी भी डाकघर या वाणिज्यिक बैंक शाखा में जाएं। माता-पिता/अभिभावक के आधार, पैन कार्ड और पहचान प्रमाण के साथ बालिका का जन्म प्रमाण पत्र जमा करें।"
    },
    "atal-pension": {
        "en": "As a citizen between 18 and 40, you qualify to join <strong>Atal Pension Yojana (APY)</strong>. You will receive a guaranteed monthly pension of <strong>₹1,000 to ₹5,000 after age 60</strong> based on contributions. <br><br><strong>How to Apply:</strong> Contact the bank where you hold your savings account. Fill out the APY registration form, choose your pension amount, and enable auto-debit.",
        "hi": "18 से 40 वर्ष के नागरिक के रूप में, आप <strong>अटल पेंशन योजना (APY)</strong> में शामिल होने के पात्र हैं। योगदान के आधार पर 60 वर्ष की आयु के बाद आपको <strong>₹1,000 से ₹5,000 की गारंटीकृत मासिक पेंशन</strong> मिलेगी। <br><br><strong>आवेदन कैसे करें:</strong> उस बैंक से संपर्क करें जहां आपका बचत खाता है। एपीवाई पंजीकरण फॉर्म भरें, अपनी पेंशन राशि चुनें, और ऑटो-डेबिट सक्षम करें।"
    },
    "skill-india-pmkvy": {
        "en": "As a <strong>Student or Youth</strong> (aged 15-45), you qualify for <strong>PMKVY Skill India</strong>. This provides <strong>free industry skill training, certifications, and placement support</strong> along with a ₹8,000 reward upon completion. <br><br><strong>How to Apply:</strong> Find accredited training centers and register online at the Skill India Digital portal: <a href='https://www.pmkvyofficial.org/' target='_blank'>pmkvyofficial.org</a>.",
        "hi": "<strong>छात्र या युवा</strong> (15-45 वर्ष) के रूप में, आप <strong>PMKVY स्किल इंडिया</strong> के लिए पात्र हैं। यह पूर्ण होने पर ₹8,000 के इनाम के साथ <strong>मुफ्त कौशल प्रशिक्षण, प्रमाणपत्र और प्लेसमेंट सहायता</strong> प्रदान करता है। <br><br><strong>आवेदन कैसे करें:</strong> मान्यता प्राप्त प्रशिक्षण केंद्र खोजें और स्किल इंडिया डिजिटल पोर्टल पर ऑनलाइन पंजीकरण करें: <a href='https://www.pmkvyofficial.org/' target='_blank'>pmkvyofficial.org</a>।"
    },
    "pm-suraksha-bima": {
        "en": "You qualify for <strong>PMSBY</strong>, a government accident insurance scheme. It covers <strong>₹2 Lakhs for accidental death/total disability</strong> for a premium of only <strong>₹20 per year</strong>. <br><br><strong>How to Apply:</strong> Submit an auto-debit consent form to the bank where your savings account is maintained. Most bank apps allow activation instantly.",
        "hi": "आप सरकारी दुर्घटना बीमा योजना <strong>PMSBY</strong> के लिए पात्र हैं। यह केवल <strong>₹20 प्रति वर्ष</strong> के प्रीमियम पर <strong>आकस्मिक मृत्यु/पूर्ण विकलांगता के लिए ₹2 लाख</strong> का कवरेज प्रदान करता है। <br><br><strong>आवेदन कैसे करें:</strong> उस बैंक में ऑटो-डेबिट सहमति फॉर्म जमा करें जहां आपका बचत खाता है। अधिकांश बैंक ऐप्स इसे तुरंत सक्रिय करने की अनुमति देते हैं।"
    },
    "pm-jeevan-jyoti": {
        "en": "You qualify for <strong>PMJJBY</strong>, a government life insurance scheme. It provides <strong>₹2 Lakhs life cover</strong> in case of death due to any reason, at a premium of <strong>₹436 per year</strong>. <br><br><strong>How to Apply:</strong> Contact your bank branch and fill out the auto-debit consent form. The premium will be automatically deducted from your savings bank account annually.",
        "hi": "आप सरकारी जीवन बीमा योजना <strong>PMJJBY</strong> के लिए पात्र हैं। यह किसी भी कारण से मृत्यु होने पर <strong>₹2 लाख का जीवन कवर</strong> प्रदान करता है, जिसका प्रीमियम <strong>₹436 प्रति वर्ष</strong> है। <br><br><strong>आवेदन कैसे करें:</strong> अपनी बैंक शाखा से संपर्क करें और ऑटो-डेबिट सहमति फॉर्म भरें। प्रीमियम आपके बचत बैंक खाते से सालाना स्वचालित रूप से काट लिया जाएगा।"
    },
    "pm-svanidhi": {
        "en": "As a street vendor, you qualify for <strong>PM SVANidhi</strong>. You can get collateral-free working capital loans of <strong>₹10,000, ₹20,000, and up to ₹50,000</strong> with a 7% interest subsidy. <br><br><strong>How to Apply:</strong> Apply online at <a href='https://pmsvanidhi.mohua.gov.in/' target='_blank'>pmsvanidhi.mohua.gov.in</a> or visit a nearby bank/CSC. You will need a Vending Certificate or Letter of Recommendation.",
        "hi": "एक स्ट्रीट वेंडर के रूप में, आप <strong>पीएम स्वनिधि</strong> के लिए पात्र हैं। आप 7% ब्याज सब्सिडी के साथ <strong>₹10,000, ₹20,000 और ₹50,000 तक</strong> का बिना गारंटी कार्यशील पूंजी ऋण प्राप्त कर सकते हैं। <br><br><strong>आवेदन कैसे करें:</strong> ऑनलाइन <a href='https://pmsvanidhi.mohua.gov.in/' target='_blank'>pmsvanidhi.mohua.gov.in</a> पर आवेदन करें या नजदीकी बैंक/सीएससी पर जाएं। आपको वेंडिंग प्रमाण पत्र या अनुशंसा पत्र की आवश्यकता होगी।"
    },
    "standup-india": {
        "en": "As a <strong>Woman Entrepreneur</strong>, you qualify for the <strong>Stand-Up India Scheme</strong>. It facilitates bank loans between <strong>₹10 Lakhs and ₹1 Crore</strong> for starting greenfield ventures in manufacturing, services, or trade. <br><br><strong>How to Apply:</strong> Apply online on the Stand-Up Mitra portal <a href='https://www.standupmitra.in/' target='_blank'>standupmitra.in</a> or visit a public bank branch. Submit a detailed project report.",
        "hi": "एक <strong>महिला उद्यमी</strong> के रूप में, आप <strong>स्टैंड-अप इंडिया योजना</strong> के लिए पात्र हैं। यह विनिर्माण, सेवाओं या व्यापार में नए ग्रीनफील्ड उद्यम शुरू करने के लिए <strong>₹10 लाख से ₹1 करोड़</strong> के बीच बैंक ऋण की सुविधा प्रदान करता है। <br><br><strong>आवेदन कैसे करें:</strong> स्टैंड-अप मित्र पोर्टल <a href='https://www.standupmitra.in/' target='_blank'>standupmitra.in</a> पर ऑनलाइन आवेदन करें या सरकारी बैंक शाखा में जाएं। विस्तृत प्रोजेक्ट रिपोर्ट जमा करें।"
    },
    "pm-fasal-bima": {
        "en": "As a <strong>Farmer</strong>, you qualify for <strong>PM Fasal Bima Yojana (PMFBY)</strong>. This insures your crops against weather hazards at extremely low farmer premiums (1.5% - 5%). <br><br><strong>How to Apply:</strong> Enroll during sowing seasons. Visit your local cooperative society, partner bank branch, or enroll online at <a href='https://pmfby.gov.in/' target='_blank'>pmfby.gov.in</a> with land patta and crop sowing proofs.",
        "hi": "एक <strong>किसान</strong> के रूप में, आप <strong>प्रधानमंत्री फसल बीमा योजना (PMFBY)</strong> के लिए पात्र हैं। यह आपकी फसलों का बहुत कम प्रीमियम (1.5% - 5%) पर मौसम के खतरों से बीमा करता है। <br><br><strong>आवेदन कैसे करें:</strong> बुवाई के मौसम के दौरान नामांकन करें। अपनी स्थानीय सहकारी समिति, भागीदार बैंक शाखा में जाएं, या भूमि पट्टा और फसल बुवाई के प्रमाण के साथ <a href='https://pmfby.gov.in/' target='_blank'>pmfby.gov.in</a> पर ऑनलाइन नामांकन करें।"
    },
    "day-nrlm": {
        "en": "As a <strong>Woman</strong> (aged 18-60) in a rural area, you qualify to join a Self-Help Group (SHG) under <strong>DAY-NRLM</strong>. SHGs receive <strong>revolving funds up to ₹15,000</strong> and bank loan interest subvention to start micro livelihoods. <br><br><strong>How to Apply:</strong> Contact the local Gram Panchayat or village organization to join an existing SHG or form a new one with 10-20 women.",
        "hi": "ग्रामीण क्षेत्र की <strong>महिला</strong> (18-60 वर्ष) के रूप में, आप <strong>DAY-NRLM</strong> के तहत स्वयं सहायता समूह (SHG) में शामिल होने के लिए पात्र हैं। एसएचजी सूक्ष्म आजीविका शुरू करने के लिए <strong>₹15,000 तक का रिवॉल्विंग फंड</strong> और बैंक ऋण ब्याज छूट प्राप्त करते हैं। <br><br><strong>आवेदन कैसे करें:</strong> किसी मौजूदा एसएचजी में शामिल होने या 10-20 महिलाओं के साथ एक नया समूह बनाने के लिए स्थानीय ग्राम पंचायत या ग्राम संगठन से संपर्क करें।"
    },
    "lakhpati-didi": {
        "en": "As a female member of an SHG, you qualify for the <strong>Lakhpati Didi</strong> program. You will receive <strong>business skill training, technical courses (like drone operations, sewing), and interest-free credits</strong> to help you achieve an annual income of ₹1 Lakh+. <br><br><strong>How to Apply:</strong> Talk to your Self-Help Group coordinator or local block office. Applications are routed through the State Rural Livelihood Missions (SRLM).",
        "hi": "एक स्वयं सहायता समूह (SHG) की महिला सदस्य के रूप में, आप <strong>लखपति दीदी</strong> कार्यक्रम के लिए पात्र हैं। आपको ₹1 लाख से अधिक की वार्षिक आय प्राप्त करने में मदद के लिए <strong>व्यावसायिक कौशल प्रशिक्षण, तकनीकी पाठ्यक्रम (जैसे ड्रोन संचालन, सिलाई) और ब्याज-मुक्त ऋण</strong> मिलेंगे। <br><br><strong>आवेदन कैसे करें:</strong> अपने स्वयं सहायता समूह के समन्वयक या स्थानीय ब्लॉक कार्यालय से बात करें। आवेदन राज्य ग्रामीण आजीविका मिशन (SRLM) के माध्यम से भेजे जाते हैं।"
    },
    "pm-jan-dhan": {
        "en": "You qualify for <strong>PM Jan Dhan Yojana (PMJDY)</strong>. Open a <strong>zero-balance bank account</strong> with a free RuPay debit card, ₹2 Lakhs built-in accident cover, and a <strong>₹10,000 overdraft facility</strong>. <br><br><strong>How to Apply:</strong> Walk into any public sector bank branch or bank mitra. Carry your Aadhaar card and two passport-size photographs to open the account instantly.",
        "hi": "आप <strong>पीएम जन धन योजना (PMJDY)</strong> के लिए पात्र हैं। एक मुफ्त रुपे डेबिट कार्ड, ₹2 लाख इन-बिल्ट दुर्घटना कवर और <strong>₹10,000 ओवरड्राफ्ट सुविधा</strong> के साथ एक <strong>शून्य-बैलेंस बैंक खाता</strong> खोलें। <br><br><strong>आवेदन कैसे करें:</strong> किसी भी सरकारी बैंक शाखा या बैंक मित्र में जाएं। तुरंत खाता खोलने के लिए अपना आधार कार्ड और दो पासपोर्ट आकार के फोटो साथ ले जाएं।"
    },
    "pm-ujjwala": {
        "en": "As a <strong>Woman</strong> from an eligible below-poverty-line household, you qualify for <strong>PM Ujjwala Yojana (PMUY)</strong> to receive a <strong>free LPG cylinder connection</strong> and ₹1,600 monetary help for a gas stove. <br><br><strong>How to Apply:</strong> Apply online at <a href='https://www.pmuy.gov.in/' target='_blank'>pmuy.gov.in</a> or visit your nearest LPG distributorship. Submit Aadhaar, BPL Ration Card, and bank details.",
        "hi": "एक पात्र गरीबी रेखा से नीचे के परिवार की <strong>महिला</strong> के रूप में, आप <strong>पीएम उज्ज्वला योजना (PMUY)</strong> के लिए पात्र हैं, जिसमें <strong>मुफ्त एलपीजी गैस कनेक्शन</strong> और गैस चूल्हे के लिए ₹1,600 की वित्तीय सहायता मिलती है। <br><br><strong>आवेदन कैसे करें:</strong> ऑनलाइन <a href='https://www.pmuy.gov.in/' target='_blank'>pmuy.gov.in</a> पर आवेदन करें या अपने निकटतम एलपीजी वितरक के पास जाएं। आधार, बीपीएल राशन कार्ड और बैंक विवरण जमा करें।"
    },
    "central-sector-scholarship": {
        "en": "As a <strong>Student</strong> (aged 17-25) with a family income under ₹4.5 Lakhs and scoring above the 80th percentile in Class 12, you qualify for this <strong>Central Sector Scholarship</strong>. It pays <strong>₹12,000 to ₹20,000 per year</strong> for degree courses. <br><br><strong>How to Apply:</strong> Register on the National Scholarship Portal (NSP) at <a href='https://scholarships.gov.in/' target='_blank'>scholarships.gov.in</a> during the open enrollment window.",
        "hi": "₹4.5 लाख से कम पारिवारिक आय वाले और कक्षा 12 में 80वें परसेंटाइल से अधिक अंक प्राप्त करने वाले <strong>छात्र</strong> (17-25 वर्ष) के रूप में, आप इस <strong>केंद्रीय क्षेत्र छात्रवृत्ति</strong> के लिए पात्र हैं। यह डिग्री पाठ्यक्रमों के लिए <strong>₹12,000 से ₹20,000 प्रति वर्ष</strong> प्रदान करता है। <br><br><strong>आवेदन कैसे करें:</strong> ओपन नामांकन विंडो के दौरान राष्ट्रीय छात्रवृत्ति पोर्टल (NSP) <a href='https://scholarships.gov.in/' target='_blank'>scholarships.gov.in</a> पर ऑनलाइन पंजीकरण करें।"
    },
    "pm-kusum": {
        "en": "As a <strong>Farmer</strong>, you qualify for the <strong>PM KUSUM Scheme</strong>. You get up to a <strong>60% subsidy</strong> to install solar water pumps and run solar power generators on barren land. <br><br><strong>How to Apply:</strong> Apply through the designated state implementation agency for renewable energy (like HAREDA, MEDA, etc.) or check guidelines on <a href='https://mnre.gov.in/' target='_blank'>mnre.gov.in</a>.",
        "hi": "एक <strong>किसान</strong> के रूप में, आप <strong>पीएम कुसुम योजना</strong> के लिए पात्र हैं। आपको सौर जल पंप स्थापित करने और बंजर भूमि पर सौर ऊर्जा जनरेटर चलाने के लिए <strong>60% तक की सब्सिडी</strong> मिलती है। <br><br><strong>आवेदन कैसे करें:</strong> अक्षय ऊर्जा के लिए नामित राज्य कार्यान्वयन एजेंसी (जैसे हरेडा, मेडा, आदि) के माध्यम से आवेदन करें या <a href='https://mnre.gov.in/' target='_blank'>mnre.gov.in</a> पर दिशानिर्देश देखें।"
    },
    "national-social-assistance": {
        "en": "As a <strong>Senior Citizen</strong> (60+) from a Below Poverty Line (BPL) family, you qualify for the <strong>NSAP Old Age Pension</strong>. You receive monthly pensions of <strong>₹200 (under 80) or ₹500 (80+)</strong>, supplemented by state matching grants. <br><br><strong>How to Apply:</strong> Obtain an application form from your Gram Panchayat, municipal ward office, or Block Office. Submit with BPL proof and age proof.",
        "hi": "गरीबी रेखा से नीचे (बीपीएल) परिवार के <strong>वरिष्ठ नागरिक</strong> (60+) के रूप में, आप <strong>एनएसएपी वृद्धावस्था पेंशन</strong> के लिए पात्र हैं। आपको <strong>₹200 (80 वर्ष से कम) या ₹500 (80+)</strong> की मासिक पेंशन मिलती है, जो राज्य के पूरक अनुदान के साथ दी जाती है। <br><br><strong>आवेदन कैसे करें:</strong> अपनी ग्राम पंचायत, नगर पालिका वार्ड कार्यालय या ब्लॉक कार्यालय से आवेदन पत्र प्राप्त करें। बीपीएल प्रमाण और आयु प्रमाण के साथ जमा करें।"
    },
    "mahila-samman": {
        "en": "As a <strong>Woman</strong>, you qualify for the <strong>Mahila Samman Savings Certificate (MSSC)</strong>. It offers a secure <strong>7.5% annual interest rate</strong> (compounded quarterly) on deposits up to ₹2 Lakhs for a 2-year tenure. <br><br><strong>How to Apply:</strong> Walk into any Post Office or authorized commercial bank branch. Complete the deposit application, submit Aadhaar and PAN card, and deposit the amount.",
        "hi": "एक <strong>महिला</strong> के रूप में, आप <strong>महिला सम्मान बचत प्रमाण पत्र (MSSC)</strong> के लिए पात्र हैं। यह 2 साल की अवधि के लिए ₹2 लाख तक की जमा राशि पर <strong>7.5% की सुरक्षित वार्षिक ब्याज दर</strong> (त्रैमासिक रूप से चक्रवृद्धि) प्रदान करता है। <br><br><strong>आवेदन कैसे करें:</strong> किसी भी डाकघर या अधिकृत वाणिज्यिक बैंक शाखा में जाएं। जमा आवेदन पूरा करें, आधार और पैन कार्ड जमा करें, और राशि जमा करें।"
    },
    "pm-yasasvi": {
        "en": "As a <strong>Student</strong> (Class 9-12) from OBC, EBC, or DNT category with family income under ₹2.5 Lakhs, you qualify for <strong>PM YASASVI Scholarship</strong>, receiving <strong>₹75,000 to ₹1,25,000 per year</strong>. <br><br><strong>How to Apply:</strong> Register on the National Scholarship Portal (NSP) or check updates from the National Testing Agency (NTA) at <a href='https://yet.nta.ac.in/' target='_blank'>yet.nta.ac.in</a> to register.",
        "hi": "₹2.5 लाख से कम पारिवारिक आय वाले ओबीसी, ईबीसी या डीएनटी श्रेणी के <strong>छात्र</strong> (कक्षा 9-12) के रूप में, आप <strong>पीएम यशस्वी छात्रवृत्ति</strong> के लिए पात्र हैं, जिसमें <strong>₹75,000 से ₹1,25,000 प्रति वर्ष</strong> प्राप्त होते हैं। <br><br><strong>आवेदन कैसे करें:</strong> राष्ट्रीय छात्रवृत्ति पोर्टल (NSP) पर पंजीकरण करें या पंजीकरण के लिए राष्ट्रीय परीक्षण एजेंसी (NTA) की वेबसाइट <a href='https://yet.nta.ac.in/' target='_blank'>yet.nta.ac.in</a> पर अपडेट देखें।"
    },
    "abdm": {
        "en": "You qualify for the <strong>Ayushman Bharat Digital Mission (ABDM)</strong>. You can generate a unique 14-digit <strong>ABHA ID Card</strong> to digitally access and share your medical records and prescriptions. <br><br><strong>How to Apply:</strong> Create your ABHA ID instantly at <a href='https://abdm.gov.in/' target='_blank'>abdm.gov.in</a> using your Aadhaar or Driving License and verifying via OTP.",
        "hi": "आप <strong>आयुष्मान भारत डिजिटल मिशन (ABDM)</strong> के लिए पात्र हैं। आप अपने मेडिकल रिकॉर्ड और नुस्खों को डिजिटल रूप से एक्सेस करने और साझा करने के लिए एक अद्वितीय 14-अंकीय <strong>एबीएचए आईडी कार्ड</strong> बना सकते हैं। <br><br><strong>आवेदन कैसे करें:</strong> अपने आधार या ड्राइविंग लाइसेंस का उपयोग करके और ओटीपी के माध्यम से सत्यापित करके <a href='https://abdm.gov.in/' target='_blank'>abdm.gov.in</a> पर तुरंत अपना एबीएचए आईडी बनाएं।"
    },
    "pm-poshan": {
        "en": "As a school-going child (Class 1-8 / aged 5-14), you qualify for <strong>PM POSHAN</strong>, which guarantees <strong>free nutritional hot cooked meals</strong> in school. <br><br><strong>How to Apply:</strong> The program is active in all government and government-aided schools; students are enrolled automatically upon school admission.",
        "hi": "स्कूल जाने वाले बच्चे (कक्षा 1-8 / उम्र 5-14 वर्ष) के रूप में, आप <strong>पीएम पोषण</strong> के लिए पात्र हैं, जो स्कूल में <strong>मुफ्त पौष्टिक गर्म पका हुआ भोजन</strong> की गारंटी देता है। <br><br><strong>आवेदन कैसे करें:</strong> यह कार्यक्रम सभी सरकारी और सरकारी सहायता प्राप्त स्कूलों में सक्रिय है; छात्रों को स्कूल प्रवेश पर स्वतः नामांकित किया जाता है।"
    },
    "ladli-behna": {
        "en": "As a <strong>Woman</strong> (aged 21-60) with family income under ₹2.5 Lakhs, you qualify for the <strong>Ladli Behna Yojana</strong>. You will receive a direct benefit transfer of <strong>₹1,250 per month</strong> into your bank account. <br><br><strong>How to Apply:</strong> Applications are filled out during offline camps organized at Gram Panchayats or Ward Offices. Keep SAMAGRA ID, Aadhaar, and bank passbook ready.",
        "hi": "₹2.5 लाख से कम पारिवारिक आय वाली <strong>महिला</strong> (21-60 वर्ष) के रूप में, आप <strong>लाडली बहना योजना</strong> के लिए पात्र हैं। आपको अपने बैंक खाते में सीधे <strong>₹1,250 प्रति माह</strong> का लाभ मिलेगा। <br><br><strong>आवेदन कैसे करें:</strong> आवेदन ग्राम पंचायतों या वार्ड कार्यालयों में आयोजित होने वाले ऑफलाइन शिविरों के दौरान भरे जाते हैं। समग्र आईडी, आधार और बैंक पासबुक तैयार रखें।"
    },
    "pm-shri": {
        "en": "As a <strong>Student</strong>, you qualify to study in upgraded smart <strong>PM-SHRI Schools</strong>, featuring modern learning labs and vocational courses. <br><br><strong>How to Apply:</strong> Admission is based on general registration at any school upgraded under the PM-SHRI scheme across the country.",
        "hi": "एक <strong>छात्र</strong> के रूप में, आप आधुनिक शिक्षण प्रयोगशालाओं और व्यावसायिक पाठ्यक्रमों से सुसज्जित स्मार्ट <strong>पीएम-श्री स्कूलों</strong> में अध्ययन करने के पात्र हैं। <br><br><strong>आवेदन कैसे करें:</strong> प्रवेश देश भर में पीएम-श्री योजना के तहत उन्नत किए गए किसी भी स्कूल में सामान्य पंजीकरण पर आधारित है।"
    },
    "elder-line": {
        "en": "As a <strong>Senior Citizen</strong> (60+), you qualify for the <strong>Elder Line (14567)</strong> helpline service. It provides <strong>free information, emotional guidance, and rescue assistance</strong> for abuse. <br><br><strong>How to Apply:</strong> No enrollment is required. Simply dial the national toll-free number <strong>14567</strong> from any telephone or mobile.",
        "hi": "एक <strong>वरिष्ठ नागरिक</strong> (60+) के रूप में, आप <strong>एल्डर लाइन (14567)</strong> हेल्पलाइन सेवा के लिए पात्र हैं। यह दुर्व्यवहार के लिए <strong>मुफ्त जानकारी, भावनात्मक मार्गदर्शन और बचाव सहायता</strong> प्रदान करता है। <br><br><strong>आवेदन कैसे करें:</strong> किसी पंजीकरण की आवश्यकता नहीं है। किसी भी टेलीफोन या मोबाइल से राष्ट्रीय टोल-फ्री नंबर <strong>14567</strong> डायल करें।"
    },
    "swadhin-bharat-pension": {
        "en": "As a veteran freedom fighter or direct eligible dependent, you qualify for the <strong>Swatantrata Sainik Samman Pension</strong> of <strong>₹26,000 to ₹30,000 per month</strong>. <br><br><strong>How to Apply:</strong> Submit your application along with relevant historic certificates and prison records to the Ministry of Home Affairs (MHA), Freedom Fighters Division.",
        "hi": "एक स्वतंत्रता सेनानी या प्रत्यक्ष पात्र आश्रित के रूप में, आप <strong>₹26,000 से ₹30,000 प्रति माह</strong> की <strong>स्वतंत्रता सैनिक सम्मान पेंशन</strong> के लिए पात्र हैं। <br><br><strong>आवेदन कैसे करें:</strong> गृह मंत्रालय (MHA), स्वतंत्रता सेनानी प्रभाग को प्रासंगिक ऐतिहासिक प्रमाणपत्रों और जेल रिकॉर्ड के साथ अपना आवेदन जमा करें।"
    },
    "standup-sc-st": {
        "en": "As an <strong>Entrepreneur</strong> from the SC/ST community, you qualify for <strong>Stand-Up India</strong>. Secure composite bank loans of <strong>₹10 Lakhs to ₹1 Crore</strong> for setting up greenfield manufacturing or trade ventures. <br><br><strong>How to Apply:</strong> Apply online on the Stand-Up Mitra portal at <a href='https://www.standupmitra.in/' target='_blank'>standupmitra.in</a> or visit a public bank branch. Select the SC/ST loan facilitation option.",
        "hi": "एससी/एसटी समुदाय के एक <strong>उद्यमी</strong> के रूप में, आप <strong>स्टैंड-अप इंडिया</strong> के लिए पात्र हैं। ग्रीनफील्ड विनिर्माण या व्यापार उद्यम स्थापित करने के लिए <strong>₹10 लाख से ₹1 करोड़</strong> का कंपोजिट बैंक ऋण प्राप्त करें। <br><br><strong>आवेदन कैसे करें:</strong> स्टैंड-अप मित्र पोर्टल <a href='https://www.standupmitra.in/' target='_blank'>standupmitra.in</a> पर ऑनलाइन आवेदन करें या सरकारी बैंक शाखा में जाएं। एससी/एसटी ऋण सुविधा विकल्प चुनें।"
    }
}

@app.post("/api/find")
def find_schemes(profile: UserProfile):
    matched = []
    for scheme in SCHEMES_DB:
        # 1. Profile/Category Match
        # Match if:
        # - Scheme is "General" (applies to all occupations)
        # - Or Scheme category matches user role
        # - Or Scheme is "Woman" and user is female
        # - Or Scheme is "Senior Citizen" and user is age >= 60
        category_match = False
        if scheme["category"] == "General":
            category_match = True
        elif scheme["category"] == profile.role:
            category_match = True
        elif scheme["category"] == "Woman" and profile.gender == "Female":
            category_match = True
        elif scheme["category"] == "Senior Citizen" and profile.age >= 60:
            category_match = True
            
        if not category_match:
            continue
            
        # 2. Age Match
        if not (scheme["min_age"] <= profile.age <= scheme["max_age"]):
            continue
            
        # 3. Gender Match
        if scheme["gender_req"] != "Any":
            if scheme["gender_req"] != profile.gender:
                continue
                
        # 4. Income Match
        if scheme["max_income"] is not None:
            if profile.income > scheme["max_income"]:
                continue
                
        matched.append(scheme)
    
    logger.info(f"Matched {len(matched)} schemes for profile: {profile.model_dump()}")
    return matched

@app.post("/api/explain")
def explain_schemes(request: ExplainRequest):
    # scheme_ids are already validated + DB-filtered by Pydantic model
    schemes_to_explain = []
    for s_id in request.scheme_ids:
        for scheme in SCHEMES_DB:
            if scheme["id"] == s_id:
                schemes_to_explain.append(scheme)
                break

    if not schemes_to_explain:
        return {"explanations": {}}

    # Try live OpenAI call via singleton client
    client = get_openai_client()
    if client is not None:
        try:
            logger.info("Calling OpenAI API for customized explanations...")
            scheme_data = json.dumps(
                [{"id": s["id"], "name": s["name"], "benefit": s["benefit"],
                  "documents": s["documents"], "description": s["description"]}
                 for s in schemes_to_explain],
                indent=2, ensure_ascii=False
            )
            prompt = (
                "You are an expert AI Guide on Indian Government schemes.\n"
                f"Citizen: role={request.profile.role}, age={request.profile.age}, "
                f"gender={request.profile.gender}, income=Rs.{request.profile.income:,.0f}, "
                f"state={request.profile.state}\n\n"
                f"Matched schemes:\n{scheme_data}\n\n"
                "For each scheme explain: why they qualify, how to apply, core benefit.\n"
                "Respond in English (en) and simple Hindi Devanagari (hi).\n"
                'Return ONLY valid JSON: {"explanations": {"scheme-id": {"en": "...", "hi": "..."}}}'
            )
            response = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "Return only raw JSON. No markdown fences."},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                response_format={"type": "json_object"},
                max_tokens=2000,
            )
            return json.loads(response.choices[0].message.content.strip())
        except Exception as e:
            logger.error(f"OpenAI API call failed, falling back: {e}")
            # fall through to mock response

    # Fallback to high-quality simulated response
    logger.info("Using simulated AI explanations (fallback/no API key)...")
    fallback_result = {"explanations": {}}
    for scheme in schemes_to_explain:
        s_id = scheme["id"]
        if s_id in MOCK_EXPLANATIONS:
            en_exp = MOCK_EXPLANATIONS[s_id]["en"]
            hi_exp = MOCK_EXPLANATIONS[s_id]["hi"]
            # Inject any dynamic placeholders
            en_exp = en_exp.replace("{age}", str(request.profile.age))
            en_exp = en_exp.replace("{gender}", request.profile.gender.lower())
            fallback_result["explanations"][s_id] = {"en": en_exp, "hi": hi_exp}
        else:
            fallback_result["explanations"][s_id] = {
                "en": (
                    f"You qualify for <strong>{scheme['name']}</strong> as a "
                    f"{request.profile.role} from {request.profile.state}. "
                    f"Benefit: {scheme['benefit']}."
                ),
                "hi": f"आप {request.profile.state} के {request.profile.role} के रूप में <strong>{scheme['name']}</strong> के लिए पात्र हैं। लाभ: {scheme['benefit']}।",
            }

    return fallback_result
@app.get("/api/schemes")
def get_all_schemes():
    logger.info(f"Retrieving all {len(SCHEMES_DB)} schemes.")
    return SCHEMES_DB


# Serve the static files under / (MUST be at the end)
app.mount("/", StaticFiles(directory="static", html=True), name="static")
