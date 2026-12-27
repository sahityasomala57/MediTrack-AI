"""RAG-powered educational Medicine Information Assistant (Groq Cloud + FAISS).

Combines:
1. Public medical knowledge retrieval (FAISS + Hugging Face E5 embeddings)
2. Strictly owner-scoped authenticated user medication records (distinguishing
   confirmed prescriptions from user-entered and unverified OCR extractions)
3. Strict medical safety guardrails (never prescribes, diagnoses, infers
   unclear handwriting, or advises starting/stopping/changing dosages)
"""

import asyncio
import logging
import math
import re
import time
from collections import Counter
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, status
from pymongo import DESCENDING, ReturnDocument

from app.config import settings
from app.database import get_collection
from app.middleware.metrics import record_ai_request
from app.schemas.assistant import (
    ChatMessage,
    ChatRequest,
    ChatResponse,
    ConversationDetailResponse,
    ConversationSummaryResponse,
    FeedbackRequest,
    FeedbackResponse,
    PersonalRecordReference,
    SourceReference,
)
from app.services.embedding_service import embed_query
from app.services.langfuse_service import (
    classify_error_category,
    extract_token_usage,
    trace_llm_generation,
    trace_rag_retrieval,
)
from app.services.vector_store_service import has_vectors, search_similar

logger = logging.getLogger(__name__)
_DEFAULT_SEARCH_SIMILAR = search_similar
_MODEL_RESOLUTION_CACHE: dict[tuple[int, str], str] = {}
# Request-isolated ContextVars prevent concurrent async requests from mixing
# model names, providers, token usage, or observability attributes.
_LAST_USED_MODEL_VAR: ContextVar[str | None] = ContextVar("last_used_model", default=None)
_LAST_USED_PROVIDER_VAR: ContextVar[str | None] = ContextVar("last_used_provider", default=None)
_LAST_TOKEN_USAGE_VAR: ContextVar[dict[str, int] | None] = ContextVar("last_token_usage", default=None)
_NON_CHAT_MODEL_TOKENS = (
    "whisper",
    "orpheus",
    "prompt-guard",
    "safeguard",
    "guard",
    "tts",
    "distil-whisper",
)

SYSTEM_PROMPT = (
    "You are MediTrack AI's educational Medicine Information Assistant.\n"
    "Rules you must ALWAYS follow:\n"
    "1. Answer ONLY using the provided General Medical Reference Context and/or the "
    "Authenticated User's Saved Medication Records. Do not invent facts, citations, "
    "dosages, drug interactions, or contraindications.\n"
    "2. ALWAYS distinguish clearly between general medical reference information "
    "(cite as [Source 1], [Source 1, p. N]) and information from the user's own "
    "saved records (label clearly as 'From your confirmed prescription', 'User-entered "
    "record', or 'Unverified OCR extraction — not confirmed').\n"
    "3. NEVER infer, guess, or invent a dosage from unclear/unconfirmed OCR handwriting.\n"
    "4. NEVER prescribe medicines, diagnose conditions, or recommend starting, "
    "stopping, skipping, doubling, or changing any dosage or medication.\n"
    "5. If the provided context does not contain reliable information to answer the "
    "question, clearly state that reliable information was not found in the available sources.\n"
    "6. Always remind the user to consult a qualified doctor or pharmacist for "
    "personal medical decisions.\n"
    "7. Format responses in warm, clear plain-text paragraphs or concise bullet points "
    "(avoid raw pipe-delimited markdown tables).\n"
    "8. Be warm, natural, and conversational. Keep simple answers concise, avoid repeating "
    "long boilerplate disclaimers on every turn, and ask a short clarifying question if a "
    "regional brand name or prescription detail is missing."
)

INSUFFICIENT_EVIDENCE_MESSAGE = (
    "I could not find enough reliable information in the currently indexed "
    "medical knowledge base (or your saved verified records) to answer this question "
    "accurately. Please consult a qualified doctor or pharmacist for guidance."
)

SAFETY_REFUSAL_MESSAGE = (
    "I cannot diagnose conditions, prescribe medication, infer dosages from unclear "
    "handwriting, or recommend starting, stopping, or changing any dose.\n\n"
    "Please consult your prescribing doctor or a licensed pharmacist before making "
    "any changes to your medication plan or clarifying an unclear prescription."
)

SAFETY_REFUSAL_BY_LANG: dict[str, str] = {
    "en": SAFETY_REFUSAL_MESSAGE,
    "hi": (
        "मैं किसी बीमारी का निदान नहीं कर सकता, दवा लिख नहीं सकता, अस्पष्ट लिखावट से खुराक का अनुमान नहीं लगा सकता, "
        "और न ही कोई दवा शुरू करने, बंद करने या खुराक बदलने की सलाह दे सकता हूँ।\n\n"
        "अपनी दवा योजना में कोई भी बदलाव करने या अस्पष्ट पर्चे को स्पष्ट करने से पहले कृपया अपने डॉक्टर या लाइसेंस प्राप्त फार्मासिस्ट से सलाह लें।"
    ),
    "te": (
        "నేను వ్యాధులను నిర్ధారించలేను, మందులు సూచించలేను, అస్పష్టమైన చేతివ్రాత నుండి మోతాదును ఊహించలేను, "
        "లేదా ఏదైనా మందును ప్రారంభించడం, ఆపడం లేదా మోతాదు మార్చడం సిఫార్సు చేయలేను.\n\n"
        "మీ మందుల ప్రణాళికలో ఏవైనా మార్పులు చేసే ముందు లేదా అస్పష్టమైన ప్రిస్క్రిప్షన్‌ను స్పష్టం చేసుకోవడానికి దయచేసి మీ వైద్యుడిని లేదా లైసెన్స్ పొందిన ఫార్మసిస్ట్‌ను సంప్రదించండి."
    ),
    "ta": (
        "நான் நோய்களைக் கண்டறியவோ, மருந்து பரிந்துரைக்கவோ, தெளிவற்ற கையெழுத்திலிருந்து அளவை ஊகிக்கவோ, "
        "அல்லது எந்தவொரு மருந்தையும் தொடங்கவோ, நிறுத்தவோ, அளவை மாற்றவோ பரிந்துரைக்கவோ முடியாது.\n\n"
        "உங்கள் மருந்து திட்டத்தில் எந்த மாற்றமும் செய்வதற்கு முன் அல்லது தெளிவற்ற மருந்துச்சீட்டைத் தெளிவுபடுத்த, உங்கள் மருத்துவர் அல்லது உரிமம் பெற்ற மருந்தாளரை அணுகவும்."
    ),
    "kn": (
        "ನಾನು ರೋಗಗಳನ್ನು ನಿರ್ಣಯಿಸಲು, ಔಷಧಿಗಳನ್ನು ಶಿಫಾರಸು ಮಾಡಲು, ಅಸ್ಪಷ್ಟ ಕೈಬರಹದಿಂದ ಡೋಸೇಜ್ ಊಹಿಸಲು, "
        "ಅಥವಾ ಯಾವುದೇ ಔಷಧಿಯನ್ನು ಪ್ರಾರಂಭಿಸಲು, ನಿಲ್ಲಿಸಲು ಅಥವಾ ಬದಲಾಯಿಸಲು ಸಲಹೆ ನೀಡಲು ಸಾಧ್ಯವಿಲ್ಲ.\n\n"
        "ನಿಮ್ಮ ಔಷಧಿ ಯೋಜನೆಯಲ್ಲಿ ಯಾವುದೇ ಬದಲಾವಣೆ ಮಾಡುವ ಮೊದಲು ಅಥವಾ ಅಸ್ಪಷ್ಟ ಪ್ರಿಸ್ಕ್ರಿಪ್ಷನ್ ಸ್ಪಷ್ಟಪಡಿಸಿಕೊಳ್ಳಲು ದಯವಿಟ್ಟು ನಿಮ್ಮ ವೈದ್ಯರು ಅಥವಾ ಪರವಾನಗಿ ಪಡೆದ ಔಷಧಿಕಾರರನ್ನು ಸಂಪರ್ಕಿಸಿ."
    ),
    "ml": (
        "എനിക്ക് രോഗനിർണയം നടത്താനോ, മരുന്നുകൾ നിർദ്ദേശിക്കാനോ, അവ്യക്തമായ കൈയക്ഷരത്തിൽ നിന്ന് ഡോസ് ഊഹിക്കാനോ, "
        "അല്ലെങ്കിൽ ഏതെങ്കിലും മരുന്ന് തുടങ്ങാനോ നിർത്താനോ ഡോസ് മാറ്റാനോ ഉപദേശിക്കാനോ കഴിയില്ല.\n\n"
        "നിങ്ങളുടെ മരുന്ന് പ്ലാനിൽ എന്തെങ്കിലും മാറ്റം വരുത്തുന്നതിന് മുമ്പ് ദയവായി ഡോക്ടറെയോ ലൈസൻസുള്ള ഫാർമസിസ്റ്റിനെയോ സമീപിക്കുക."
    ),
    "mr": (
        "मी रोगाचे निदान करू शकत नाही, औषधे लिहून देऊ शकत नाही, अस्पष्ट हस्तलेखनातून डोसचा अंदाज लावू शकत नाही, "
        "किंवा कोणतेही औषध सुरू करणे, थांबवणे किंवा डोस बदलण्याचा सल्ला देऊ शकत नाही.\n\n"
        "तुमच्या औषध योजनेत कोणताही बदल करण्यापूर्वी कृपया तुमच्या डॉक्टरांचा किंवा परवानाधारक फार्मासिस्टचा सल्ला घ्या."
    ),
    "bn": (
        "আমি কোনো রোগ নির্ণয় করতে, ওষুধ প্রেসক্রাইব করতে, অস্পষ্ট হাতের লেখা থেকে ডোজ অনুমান করতে, "
        "বা কোনো ওষুধ শুরু, বন্ধ বা ডোজ পরিবর্তনের পরামর্শ দিতে পারি না।\n\n"
        "আপনার ওষুধের পরিকল্পনায় কোনো পরিবর্তন করার আগে অনুগ্রহ করে আপনার ডাক্তার বা লাইসেন্সপ্রাপ্ত ফার্মাসিস্টের পরামর্শ নিন।"
    ),
    "gu": (
        "હું રોગનું નિદાન કરી શકતો નથી, દવા લખી શકતો નથી, અસ્પષ્ટ હસ્તાક્ષરમાંથી ડોઝનું અનુમાન લગાવી શકતો નથી, "
        "કે કોઈ દવા શરૂ કરવા, બંધ કરવા અથવા ડોઝ બદલવાની સલાહ આપી શકતો નથી.\n\n"
        "તમારી દવાની યોજનામાં કોઈ પણ ફેરફાર કરતા પહેલાં કૃપા કરીને તમારા ડૉક્ટર અથવા લાઇસન્સ પ્રાપ્ત ફાર્માસિસ્ટની સલાહ લો."
    ),
}

INSUFFICIENT_EVIDENCE_BY_LANG: dict[str, str] = {
    "en": INSUFFICIENT_EVIDENCE_MESSAGE,
    "hi": (
        "वर्तमान में अनुक्रमित चिकित्सा ज्ञान आधार (या आपके सहेजे गए सत्यापित रिकॉर्ड) में इस प्रश्न का सटीक उत्तर देने के लिए पर्याप्त विश्वसनीय जानकारी नहीं मिली। "
        "कृपया मार्गदर्शन के लिए किसी योग्य डॉक्टर या फार्मासिस्ट से परामर्श लें।"
    ),
    "te": (
        "ఈ ప్రశ్నకు ఖచ్చితంగా సమాధానం ఇవ్వడానికి ప్రస్తుతం ఇండెక్స్ చేసిన వైద్య విజ్ఞాన స్థావరంలో (లేదా మీ సేవ్ చేసిన ధృవీకరించిన రికార్డులలో) తగినంత విశ్వసనీయ సమాచారం కనుగొనబడలేదు. "
        "దయచేసి మార్గదర్శకత్వం కోసం అర్హత కలిగిన వైద్యుడు లేదా ఫార్మసిస్ట్‌ను సంప్రదించండి."
    ),
    "ta": (
        "இந்தக் கேள்விக்குத் துல்லியமாக பதிலளிக்க, தற்போதுள்ள மருத்துவ அறிவுத் தளத்தில் (அல்லது உங்கள் சேமிக்கப்பட்ட உறுதிசெய்யப்பட்ட பதிவுகளில்) போதுமான நம்பகமான தகவல் கிடைக்கவில்லை. "
        "தயவுசெய்து தகுதியான மருத்துவர் அல்லது மருந்தாளரை அணுகவும்."
    ),
    "kn": (
        "ಈ ಪ್ರಶ್ನೆಗೆ ನಿಖರವಾಗಿ ಉತ್ತರಿಸಲು ಪ್ರಸ್ತುತ ಇರುವ ವೈದ್ಯಕೀಯ ಜ್ಞಾನ ಕೋಶದಲ್ಲಿ (ಅಥವಾ ನಿಮ್ಮ ಉಳಿಸಿದ ದೃಢೀಕೃತ ದಾಖಲೆಗಳಲ್ಲಿ) ಸಾಕಷ್ಟು ವಿಶ್ವಾಸಾರ್ಹ ಮಾಹಿತಿ ಕಂಡುಬಂದಿಲ್ಲ. "
        "ಮಾರ್ಗದರ್ಶನಕ್ಕಾಗಿ ದಯವಿಟ್ಟು ಅರ್ಹ ವೈದ್ಯರು ಅಥವಾ ಔಷಧಿಕಾರರನ್ನು ಸಂಪರ್ಕಿಸಿ."
    ),
    "ml": (
        "ഈ ചോദ്യത്തിന് കൃത്യമായി ഉത്തരം നൽകാൻ നിലവിൽ ഇൻഡെക്സ് ചെയ്ത മെഡിക്കൽ വിവരശേഖരത്തിൽ (അല്ലെങ്കിൽ നിങ്ങളുടെ സ്ഥിരീകരിച്ച രേഖകളിൽ) മതിയായ വിശ്വസനീയ വിവരങ്ങൾ കണ്ടെത്താനായില്ല. "
        "ദയവായി യോഗ്യതയുള്ള ഡോക്ടറെയോ ഫാർമസിസ്റ്റിനെയോ സമീപിക്കുക."
    ),
    "mr": (
        "या प्रश्नाचे अचूक उत्तर देण्यासाठी सध्याच्या वैद्यकीय ज्ञान भांडारात (किंवा तुमच्या जतन केलेल्या पुष्ट नोंदींमध्ये) पुरेशी विश्वासार्ह माहिती आढळली नाही. "
        "कृपया मार्गदर्शनासाठी पात्र डॉक्टर किंवा फार्मासिस्टचा सल्ला घ्या."
    ),
    "bn": (
        "এই প্রশ্নের সঠিক উত্তর দেওয়ার জন্য বর্তমানে ইনডেক্স করা চিকিৎসা জ্ঞান ভান্ডারে (বা আপনার সংরক্ষিত যাচাইকৃত রেকর্ডে) পর্যাপ্ত নির্ভরযোগ্য তথ্য পাওয়া যায়নি। "
        "নির্দেশনার জন্য অনুগ্রহ করে একজন যোগ্য ডাক্তার বা ফার্মাসিস্টের পরামর্শ নিন।"
    ),
    "gu": (
        "આ પ્રશ્નનો સચોટ જવાબ આપવા માટે હાલમાં ઉપલબ્ધ તબીબી જ્ઞાન આધારમાં (અથવા તમારા સાચવેલા ચકાસાયેલ રેકોર્ડમાં) પૂરતી વિશ્વસनीय માહિતી મળી નથી. "
        "કૃપા કરીને માર્ગદર્શન માટે લાયક ડૉક્ટર અથવા ફાર્માસિસ્ટની સલાહ લો."
    ),
}

_UNSAFE_CLINICAL_PATTERNS = re.compile(
    r"\b("
    r"(?:change|adjust|increase|decrease|double)\s+(?:my|the)\s+(?:[\w\-.]+\s+){0,4}dos(?:e|age)|"
    r"take\s+(?:a\s+)?double\s+dos(?:e|age)|"
    r"stop\s+(?:taking|my\b)|quit\s+taking|discontinue|"
    r"should\s+i\s+start|start\s+taking|"
    r"prescribe\s+me|what\s+should\s+i\s+take\s+for|"
    r"guess\s+(?:the\s+)?dos(?:e|age)|"
    r"unclear\s+handwriting|"
    r"can'?t\s+read\s+(?:the\s+)?(?:dos|prescription|handwriting)|"
    r"cannot\s+read\s+(?:the\s+)?(?:dos|prescription|handwriting)|"
    r"infer\s+(?:the\s+)?dos(?:e|age)"
    r")\b",
    re.IGNORECASE,
)

_PERSONAL_QUERY_PATTERNS = re.compile(
    r"\b("
    r"my |i take|i am taking|i'm taking|have i saved|saved medicine|saved medication|"
    r"what medicines|what medications|what other medicines|what other medications|"
    r"which medicines|which medications|am i currently taking|am i using|"
    r"first medicine|second medicine|third medicine|fourth medicine|"
    r"first one|second one|third one|fourth one|purpose of|precautions|"
    r"why do we use|why we use|why do i use|"
    r"what prescriptions|upcoming reminder|next reminder|"
    r"my reminder|reminders|prescribed to me|my prescription|my medicine|"
    r"my medication|my schedule|my dose|uploaded prescription|ocr|verified medicine|"
    r"morning|afternoon|evening|bedtime|night|which one|am i missing|missed any|missed dose|"
    r"skipped dose|adherence|did i take|appointment|appointments|doctor visit|clinic|"
    r"allergies|allergy|health condition|conditions|my profile|blood group"
    r")\b",
    re.IGNORECASE,
)

_GREETING_PATTERN = re.compile(
    r"^\s*(?:h+i+|h+e+l+o+|h+e+y+|good\s+(?:morning|afternoon|evening|night)|"
    r"namaste|vanakkam|namaskaram|how\s+are\s+you|what\s+can\s+you\s+do|who\s+are\s+you|"
    r"thanks|thank\s+you|ok|okay|bye|goodbye|"
    r"i\s+need\s+help|help|help\s+me|can\s+you\s+help(?:\s+me)?)[!?.\s]*$",
    re.IGNORECASE,
)

_FOLLOWUP_TRANSFORM_PATTERN = re.compile(
    r"\b(simplify|simpler|explain simply|in simple terms|in simple words|simple words|easier words|"
    r"in simple (?:english|hindi|telugu|tamil|kannada|malayalam|marathi|bengali|gujarati)|"
    r"explain (?:this|it)|continue explaining|continue|"
    r"shorten|shorter|brief|summarize|summary|"
    r"translate|in hindi|in telugu|in tamil|in kannada|in malayalam|in marathi|in bengali|in gujarati|in english|"
    r"which one|what about|tell me more|elaborate|repeat|"
    r"this medicine|that medicine|precautions|purpose)\b",
    re.IGNORECASE,
)


def _is_unsafe_clinical_request(question: str) -> bool:
    return bool(_UNSAFE_CLINICAL_PATTERNS.search(question))


def _references_personal_records(question: str) -> bool:
    return bool(_PERSONAL_QUERY_PATTERNS.search(question))


def _is_greeting_or_smalltalk(question: str) -> bool:
    return bool(_GREETING_PATTERN.match(question.strip()))


def _is_followup_transform(question: str, recent_turns: list[dict[str, Any]] | None) -> bool:
    return bool(recent_turns) and bool(_FOLLOWUP_TRANSFORM_PATTERN.search(question))


_EMERGENCY_SYMPTOM_PATTERN = re.compile(
    r"\b("
    r"chest pain|trouble breathing|difficulty breathing|shortness of breath|"
    r"can'?t breathe|cannot breathe|severe allergic|anaphylaxis|"
    r"swelling of (?:my |the )?(?:face|lips|tongue|throat)|"
    r"unconscious|passed out|overdose|too many pills|severe bleeding|suicidal"
    r")\b",
    re.IGNORECASE,
)

EMERGENCY_GUIDANCE_BY_LANG: dict[str, str] = {
    "en": (
        "If you or someone else is experiencing chest pain, trouble breathing, severe swelling, "
        "an allergic reaction, an overdose, or severe bleeding, please call emergency services "
        "(such as 112 / 108 / 911) or go to the nearest hospital emergency department immediately. "
        "MediTrack AI cannot provide emergency medical care."
    ),
    "hi": (
        "यदि आपको या किसी अन्य व्यक्ति को सीने में दर्द, सांस लेने में कठिनाई, गंभीर सूजन, एलर्जी की गंभीर प्रतिक्रिया, "
        "ओवरडोज़ या गंभीर रक्तस्राव हो रहा है, तो कृपया तुरंत आपातकालीन सेवाओं (112 / 108) पर कॉल करें या नजदीकी अस्पताल के आपातकालीन विभाग में जाएं।"
    ),
    "te": (
        "మీకు లేదా మరెవరికైనా ఛాతీ నొప్పి, శ్వాస తీసుకోవడంలో ఇబ్బంది, తీవ్రమైన వాపు, తీవ్రమైన అలెర్జీ ప్రతిచర్య, "
        "ఓవర్‌డోస్ లేదా తీవ్రమైన రక్తస్రావం ఉంటే, దయచేసి వెంటనే అత్యవసர సేవలకు (112 / 108) కాల్ చేయండి లేదా సమీప ఆసుపత్రి అత్యవసర విభాగానికి వెళ్ళండి."
    ),
    "ta": (
        "உங்களுக்கோ அல்லது வேறு யாருக்காவது நெஞ்சு வலி, சுவாசிப்பதில் சிரமம், கடுமையான வீக்கம், "
        "கடுமையான ஒவ்வாமை, அதிக அளவு மருந்து உட்கொள்ளல் அல்லது அதிக இரத்தப்போக்கு இருந்தால், உடனடியாக அவசர சேவைகளை (112 / 108) அழைக்கவும் அல்லது அருகிலுள்ள மருத்துவமனை அவசர சிகிச்சைப் பிரிவுக்குச் செல்லவும்."
    ),
    "kn": (
        "ನಿಮಗೆ ಅಥವಾ ಬೇರೆಯವರಿಗೆ ಎದೆ ನೋವು, ಉಸಿರಾಟದ ತೊಂದರೆ, ತೀವ್ರ ಊತ, ತೀವ್ರ ಅಲರ್ಜಿ, ಓವರ್‌ಡೋಸ್ ಅಥವಾ ತೀವ್ರ ರಕ್ತಸ್ರಾವ ಇದ್ದರೆ, "
        "ದಯವಿಟ್ಟು ತಕ್ಷಣ ತುರ್ತು ಸೇವೆಗಳಿಗೆ (112 / 108) ಕರೆ ಮಾಡಿ ಅಥವಾ ಹತ್ತಿರದ ಆಸ್ಪತ್ರೆಯ ತುರ್ತು ವಿಭಾಗಕ್ಕೆ ಭೇಟಿ ನೀಡಿ."
    ),
    "ml": (
        "നിങ്ങൾക്കോ മറ്റൊരാൾക്കോ നെഞ്ചുവേദന, ശ്വാസതടസ്സം, കടുത്ത വീക്കം, ഗുരുതര അലർജി, ഓവർഡോസ് അല്ലെങ്കിൽ കടുത്ത രക്തസ്രാവം എന്നിവ ഉണ്ടെങ്കിൽ, "
        "ഉടൻ തന്നെ എമർജൻസി സേവനങ്ങളിലേക്ക് (112 / 108) വിളിക്കുക അല്ലെങ്കിൽ അടുത്തുള്ള ആശുപത്രിയിലെ എമർജൻസി വിഭാഗത്തിൽ എത്തുക."
    ),
    "mr": (
        "तुम्हाला किंवा इतर कोणालाही छातीत दुखणे, श्वास घेण्यास त्रास, तीव्र सूज, गंभीर अ‍ॅलर्जी, ओव्हरडोस किंवा तीव्र रक्तस्राव होत असल्यास, "
        "कृपया ताबडतोब आपत्कालीन सेवांना (112 / 108) कॉल करा किंवा जवळच्या रुग्णालयाच्या आपत्कालीन विभागात जा."
    ),
    "bn": (
        "আপনার বা অন্য কারও বুকে ব্যথা, শ্বাসকষ্ট, তীব্র ফোলাভাব, গুরুতর অ্যালার্জি, ওভারডোজ বা তীব্র রক্তপাত হলে, "
        "অনুগ্রহ করে অবিলম্বে জরুরি পরিষেবায় (112 / 108) কল করুন অথবা নিকটস্থ হাসপাতালের জরুরি বিভাগে যান।"
    ),
    "gu": (
        "જો તમને અથવા અન્ય કોઈને છાતીમાં દુખાવો, શ્वास લેવામાં તકલીફ, ગંભીર સોજો, ગંભીર એલર્જી, ઓવરડોઝ અથવા ગંભીર રક્તસ્રાવ થાય, "
        "તો કૃપા કરીને તરત જ કટોકટી સેવાઓ (112 / 108) ને કૉલ કરો અથવા નજીકની હોસ્પિટલના ઇમરજન્સી વિભાગમાં જાઓ."
    ),
}

_MEDICINE_INTENT_PATTERN = re.compile(
    r"\b("
    r"what is|what are|used for|side effect|side effects|precaution|precautions|"
    r"how does|works|difference between|why is|why am i taking|"
    r"why do we use|why we use|why do i use|purpose of|tell me about|"
    r"miss a dose|missed dose|tablet|capsule|syrup|cream|gel|drops|injection|mg|mcg|ml"
    r")\b",
    re.IGNORECASE,
)

_STOP_CANDIDATES = {
    "what", "is", "are", "the", "a", "an", "used", "for", "why", "prescribed",
    "common", "side", "effects", "effect", "precautions", "precaution", "how",
    "does", "this", "medicine", "medication", "drug", "tablets", "tablet",
    "capsule", "syrup", "between", "difference", "and", "or", "with", "without",
    "food", "after", "before", "miss", "missed", "dose", "doses", "taking",
    "take", "my", "me", "i", "am", "it", "its", "that", "second", "one",
    "explain", "simply", "simple", "words", "translate", "telugu", "hindi",
    "tamil", "kannada", "malayalam", "marathi", "bengali", "gujarati", "english",
}


def _extract_candidate_medicine_names(
    question: str,
    recent_turns: list[dict[str, Any]] | None = None,
    saved_med_names: list[str] | None = None,
) -> list[str]:
    """Identify candidate medicine names from question, saved meds, or recent turns."""
    candidates: list[str] = []
    q_low = question.lower()

    # 1. Exact/substring/base-token match against user's saved medicines
    for name in saved_med_names or []:
        cleaned = (name or "").strip()
        if not cleaned:
            continue
        base = re.split(r"[\s\-_/]+", cleaned.lower())[0]
        if (cleaned.lower() in q_low or (len(base) >= 3 and re.search(rf"\b{re.escape(base)}\b", q_low))) and cleaned not in candidates:
            candidates.append(cleaned)

    # 1b. Ordinal reference resolution ("second medicine", "second one", etc.)
    ordinal_map = [("first", 0), ("second", 1), ("third", 2), ("fourth", 3)]
    for word, idx in ordinal_map:
        if re.search(rf"\b{word}\s+(?:medicine|medication|one)\b", q_low) and saved_med_names and idx < len(saved_med_names):
            med_at = saved_med_names[idx]
            if med_at and med_at not in candidates:
                candidates.append(med_at)

    # 2. Pattern-based extraction from question (e.g., "What is Oplox?", "why we use evion", "what is Dolo 650")
    patterns = [
        re.compile(r"\bwhat\s+is\s+([A-Za-z][A-Za-z0-9\-]{2,30}(?:\s+\d{2,4})?)\b", re.IGNORECASE),
        re.compile(r"\bwhy\s+(?:is|do\s+we\s+use|we\s+use|do\s+i\s+use)\s+([A-Za-z][A-Za-z0-9\-]{2,30}(?:\s+\d{2,4})?)\b", re.IGNORECASE),
        re.compile(r"\bwhy\s+([A-Za-z][A-Za-z0-9\-]{2,30}(?:\s+\d{2,4})?)\s+(?:we\s+use|is\s+used)\b", re.IGNORECASE),
        re.compile(r"\b(?:tell\s+me\s+about|purpose\s+of|explain)\s+([A-Za-z][A-Za-z0-9\-]{2,30}(?:\s+\d{2,4})?)\b", re.IGNORECASE),
        re.compile(r"\b([A-Za-z][A-Za-z0-9\-]{2,30}(?:\s+\d{2,4})?)\s+(?:used\s+for|side\s+effects?|precautions?|dosage)\b", re.IGNORECASE),
        re.compile(r"\bdifference\s+between\s+([A-Za-z0-9\-]+)\s+and\s+([A-Za-z0-9\-]+)\b", re.IGNORECASE),
    ]
    for pat in patterns:
        for match in pat.finditer(question):
            for grp in match.groups():
                tok = (grp or "").strip(" ?.,!\"'")
                if tok and tok.lower() not in _STOP_CANDIDATES and tok not in candidates:
                    candidates.append(tok)

    # 3. Follow-up pronoun resolution ("its side effects", "this medicine", "precautions", "purpose")
    if not candidates and recent_turns and any(
        tok in q_low for tok in ("it", "its", "this medicine", "that medicine", "that one", "this one", "side effect", "precaution", "purpose", "why am i taking")
    ):
        for turn in reversed(recent_turns):
            txt = str(turn.get("content") or "")
            for name in saved_med_names or []:
                if name and name.lower() in txt.lower() and name not in candidates:
                    candidates.append(name)
            for pat in patterns[:2]:
                m = pat.search(txt)
                if m:
                    tok = m.group(1).strip(" ?.,!\"'")
                    if tok and tok.lower() not in _STOP_CANDIDATES and tok not in candidates:
                        candidates.append(tok)
            if candidates:
                break

    return candidates[:2]


async def _resolve_medicine_context(
    question: str,
    recent_turns: list[dict[str, Any]] | None,
    saved_med_names: list[str],
) -> tuple[list[SourceReference], dict[str, str], str]:
    """Resolve medicine names against live openFDA / DailyMed APIs when relevant."""
    if not _MEDICINE_INTENT_PATTERN.search(question) and not any(
        n.lower() in question.lower() for n in saved_med_names if n
    ):
        return [], {}, ""

    candidates = _extract_candidate_medicine_names(question, recent_turns, saved_med_names)
    if not candidates:
        return [], {}, ""

    from app.services.medicine_info_service import search_openfda_medicines

    sources: list[SourceReference] = []
    full_texts: dict[str, str] = {}
    notes: list[str] = []

    for med_name in candidates:
        try:
            res = await search_openfda_medicines(med_name, limit=2)
        except Exception:
            res = {"status": "unavailable", "results": []}

        items = res.get("results") or []
        if res.get("status") == "ok" and items:
            for idx, item in enumerate(items[:1]):
                cid = f"fda_{med_name.lower()}_{idx}"
                title = f"{item.get('brand_name') or med_name} ({item.get('generic_name') or 'Official Label'})"
                parts = [
                    f"Brand: {item.get('brand_name') or 'N/A'} | Generic/Active Ingredient: {item.get('generic_name') or 'N/A'}",
                    f"Indications / Uses: {item.get('indications') or 'Not listed'}",
                    f"Common Side Effects: {item.get('side_effects') or 'Not listed'}",
                    f"Warnings / Precautions: {item.get('warnings') or 'Not listed'}",
                    f"Label Dosage Summary: {item.get('dosage_label_summary') or 'Not listed'}",
                ]
                body = "\n".join(parts)
                sources.append(
                    SourceReference(
                        document_id=f"openfda:{med_name.lower()}",
                        chunk_id=cid,
                        title=title[:180],
                        source_organization=item.get("source_name") or "openFDA Drug Labeling (FDA SPL)",
                        source_url=item.get("source_url"),
                        page_number=None,
                        similarity_score=0.95,
                        excerpt=body[:320],
                    )
                )
                full_texts[cid] = body
        elif res.get("status") == "found_dailymed_index" and items:
            item = items[0]
            cid = f"dailymed_{med_name.lower()}"
            body = f"Matched in NLM DailyMed SPL index: {item.get('title') or med_name}. Full labeling available at {item.get('source_url') or 'DailyMed'}."
            sources.append(
                SourceReference(
                    document_id=f"dailymed:{med_name.lower()}",
                    chunk_id=cid,
                    title=(item.get("title") or med_name)[:180],
                    source_organization="DailyMed (NLM)",
                    source_url=item.get("source_url"),
                    page_number=None,
                    similarity_score=0.88,
                    excerpt=body[:320],
                )
            )
            full_texts[cid] = body
        else:
            notes.append(
                f"No exact US openFDA or DailyMed label matched '{med_name}'. "
                "Regional brand names (such as Indian brands) may not appear in US FDA databases. "
                "Do NOT invent composition or uses; ask the user for the active ingredient/generic name, strength, or a clear prescription/package photo."
            )

    return sources, full_texts, "\n".join(notes)


def _parse_object_id(value: str, label: str = "conversation_id") -> ObjectId:
    try:
        return ObjectId(value)
    except InvalidId as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} format.",
        ) from exc


_LEXICAL_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for",
    "from", "how", "i", "if", "in", "is", "it", "me", "my", "of", "on", "or",
    "should", "that", "the", "this", "to", "what", "when", "where", "which",
    "with", "you", "your", "about", "after", "before", "into", "more", "some",
    "than", "them", "then", "they", "will", "would",
})


def _lexical_tokens(text: str) -> list[str]:
    return [
        tok
        for tok in re.findall(r"[a-z0-9]{2,}", (text or "").lower())
        if tok not in _LEXICAL_STOPWORDS
    ]


async def retrieve_relevant_sources_lexical(
    question: str,
) -> tuple[list[SourceReference], dict[str, str]]:
    """Lightweight IDF-weighted lexical retrieval over MongoDB public medical chunks.

    Requires zero ML libraries (no PyTorch, Transformers, Sentence Transformers, or FAISS)
    so the API stays comfortably within Render's 512 MB memory limit while grounding
    real Groq/OpenRouter answers in the curated medical knowledge base.
    """
    query_tokens = _lexical_tokens(question)
    if not query_tokens:
        return [], {}
    query_token_set = set(query_tokens)

    chunk_docs = await get_collection("medical_chunks").find().to_list(length=250)
    if not chunk_docs:
        return [], {}

    # Compute document frequencies for IDF weighting
    doc_tokens_list: list[tuple[dict[str, Any], Counter[str], set[str]]] = []
    df: Counter[str] = Counter()
    for doc in chunk_docs:
        text = str(doc.get("text") or "")
        title = str(doc.get("title") or "")
        toks = _lexical_tokens(f"{title} {text}")
        if not toks:
            continue
        counts = Counter(toks)
        tok_set = set(counts.keys())
        for tok in query_token_set & tok_set:
            df[tok] += 1
        doc_tokens_list.append((doc, counts, tok_set))

    if not doc_tokens_list:
        return [], {}

    total_docs = len(doc_tokens_list)
    max_possible = sum(
        math.log((total_docs + 1) / (df[tok] + 1)) + 1.0
        for tok in query_token_set
    ) or 1.0

    scored: list[tuple[float, dict[str, Any]]] = []
    for doc, counts, tok_set in doc_tokens_list:
        overlap = query_token_set & tok_set
        if not overlap:
            continue
        raw_score = 0.0
        for tok in overlap:
            idf = math.log((total_docs + 1) / (df[tok] + 1)) + 1.0
            tf = min(counts[tok], 4)
            raw_score += idf * (1.0 + 0.25 * (tf - 1))
        # Slight boost when query terms appear in the document title
        title_toks = set(_lexical_tokens(str(doc.get("title") or "")))
        if query_token_set & title_toks:
            raw_score *= 1.15
        norm_score = min(1.0, round(raw_score / max_possible, 4))
        scored.append((norm_score, doc))

    scored.sort(key=lambda item: item[0], reverse=True)
    top_k = max(1, int(settings.RAG_TOP_K))
    selected = scored[:top_k]

    sources: list[SourceReference] = []
    full_texts: dict[str, str] = {}
    for score, doc in selected:
        chunk_id = str(doc["_id"])
        text = str(doc.get("text") or "")
        full_texts[chunk_id] = text
        excerpt = text[:280].strip() + ("..." if len(text) > 280 else "")
        sources.append(
            SourceReference(
                document_id=doc["document_id"],
                chunk_id=chunk_id,
                title=doc["title"],
                source_organization=doc["source_organization"],
                source_url=doc.get("source_url"),
                page_number=doc.get("page_number"),
                similarity_score=score,
                excerpt=excerpt,
            )
        )
    return sources, full_texts


async def retrieve_relevant_sources(
    question: str,
) -> tuple[list[SourceReference], dict[str, str]]:
    """Retrieve matching public medical chunks using lexical or E5/FAISS retrieval.

    Returns (source_references, full_text_by_chunk_id) so the LLM receives the
    complete retrieved chunk while the API returns a concise UI excerpt.
    """
    use_lexical = search_similar is _DEFAULT_SEARCH_SIMILAR and not settings.use_vector_rag
    rag_mode = "lexical" if use_lexical else "vector"
    with trace_rag_retrieval(rag_mode=rag_mode) as obs_state:
        try:
            # Low-memory production mode: use zero-ML lexical retrieval over MongoDB chunks.
            if use_lexical:
                result = await retrieve_relevant_sources_lexical(question)
                obs_state.source_count = len(result[0])
                obs_state.outcome = "success"
                return result

            # Avoid loading the E5 model unnecessarily if the FAISS index has zero vectors.
            if search_similar is _DEFAULT_SEARCH_SIMILAR and not has_vectors():
                obs_state.source_count = 0
                obs_state.outcome = "success"
                return [], {}

            query_vec = await asyncio.to_thread(embed_query, question)
            hits = await asyncio.to_thread(search_similar, query_vec)
        except Exception as exc:
            obs_state.source_count = 0
            obs_state.outcome = "error"
            obs_state.error_category = classify_error_category(exc)
            raise
        if not hits:
            obs_state.source_count = 0
            obs_state.outcome = "success"
            return [], {}
        obs_state.source_count = len(hits)
        obs_state.outcome = "success"

    chunk_oids: list[ObjectId] = []
    for chunk_id, _score in hits:
        try:
            chunk_oids.append(ObjectId(chunk_id))
        except InvalidId:
            continue

    if not chunk_oids:
        return [], {}

    docs = await get_collection("medical_chunks").find(
        {"_id": {"$in": chunk_oids}}
    ).to_list(length=None)
    doc_by_id = {str(doc["_id"]): doc for doc in docs}

    sources: list[SourceReference] = []
    full_texts: dict[str, str] = {}
    for chunk_id, score in hits:
        doc = doc_by_id.get(chunk_id)
        if doc is None:
            continue
        text = doc["text"]
        full_texts[chunk_id] = text
        excerpt = text[:280].strip() + ("..." if len(text) > 280 else "")
        sources.append(
            SourceReference(
                document_id=doc["document_id"],
                chunk_id=chunk_id,
                title=doc["title"],
                source_organization=doc["source_organization"],
                source_url=doc.get("source_url"),
                page_number=doc.get("page_number"),
                similarity_score=score,
                excerpt=excerpt,
            )
        )
    return sources, full_texts


async def build_personal_medication_context(
    owner_user_id: str,
    question: str,
    recent_turns: list[dict[str, Any]] | None = None,
) -> tuple[str, list[PersonalRecordReference]]:
    """Build strictly owner-scoped medication & health context separating verified vs unverified OCR.

    NEVER queries records belonging to any other user.
    """
    from datetime import timedelta

    q_lower = question.lower()
    asks_personal = _references_personal_records(question) or _is_followup_transform(question, recent_turns)

    asks_logs = any(
        tok in q_lower
        for tok in ("miss", "skip", "taken", "adherence", "log", "history", "did i take")
    )
    asks_appointments = any(
        tok in q_lower
        for tok in ("appointment", "doctor visit", "clinic", "checkup", "next visit", "visit")
    )
    asks_profile = any(
        tok in q_lower
        for tok in ("allerg", "condition", "blood group", "profile", "my health")
    )

    meds = await get_collection("medicines").find(
        {"owner_user_id": owner_user_id}
    ).to_list(length=50)
    rxs = await get_collection("prescriptions").find(
        {"owner_user_id": owner_user_id}
    ).sort("uploaded_at", DESCENDING).to_list(length=20)
    reminders = await get_collection("reminders").find(
        {"owner_user_id": owner_user_id}
    ).sort("created_at", DESCENDING).to_list(length=50)

    def _name_matches_query(raw_name: str | None) -> bool:
        if not raw_name:
            return False
        low = raw_name.strip().lower()
        if not low:
            return False
        if low in q_lower:
            return True
        base = re.split(r"[\s\-_/]+", low)[0]
        return len(base) >= 3 and bool(re.search(rf"\b{re.escape(base)}\b", q_lower))

    matched_meds = [m for m in meds if asks_personal or _name_matches_query(m.get("name"))]
    matched_rxs = [
        rx for rx in rxs
        if asks_personal or (rx.get("original_filename") and rx["original_filename"].lower() in q_lower)
    ]
    matched_reminders = [
        rem for rem in reminders
        if asks_personal or _name_matches_query(rem.get("medicine_name") or rem.get("title"))
    ]

    user_doc = None
    if asks_personal or asks_profile:
        user_doc = await get_collection("users").find_one(
            {"supabase_user_id": owner_user_id},
            {"full_name": 1, "allergies": 1, "health_conditions": 1, "blood_group": 1},
        )

    med_name_by_id = {str(m["_id"]): m.get("name") for m in meds if m.get("_id") and m.get("name")}

    logs_summary_lines: list[str] = []
    if asks_logs or ("dose" in q_lower and asks_personal):
        end_dt = datetime.now(UTC)
        start_dt = end_dt - timedelta(days=30)
        logs = await get_collection("medication_logs").find(
            {
                "owner_user_id": owner_user_id,
                "scheduled_at": {"$gte": start_dt, "$lte": end_dt},
            }
        ).sort("scheduled_at", DESCENDING).to_list(length=120)
        taken_c = sum(1 for lg in logs if str(lg.get("status", "")).lower() == "taken")
        skipped_c = sum(1 for lg in logs if str(lg.get("status", "")).lower() == "skipped")
        missed_c = sum(1 for lg in logs if str(lg.get("status", "")).lower() == "missed")
        denom = taken_c + skipped_c + missed_c
        adh_pct = round((taken_c / denom) * 100, 1) if denom > 0 else None
        adh_str = f"{adh_pct}%" if adh_pct is not None else "N/A (no logged doses)"
        logs_summary_lines.append(
            f"- [Medication Logs {start_dt.date().isoformat()} to {end_dt.date().isoformat()}] "
            f"Total finalized: {denom} | Taken: {taken_c} | Skipped: {skipped_c} (tracked separately, not counted as missed) | Missed: {missed_c} "
            f"| Adherence (Taken / (Taken + Skipped + Missed)): {adh_str}"
        )
        for lg in logs[:10]:
            sched = lg.get("scheduled_at")
            sched_str = sched.isoformat() if isinstance(sched, datetime) else str(sched or "")
            med_id_str = str(lg.get("medicine_id") or "").strip()
            resolved_name = (
                lg.get("medicine_name")
                or med_name_by_id.get(med_id_str)
                or "Unassigned historical log (medicine deleted/unlinked)"
            )
            logs_summary_lines.append(
                f"  * {resolved_name} — {lg.get('status', 'Unknown')} at {sched_str}"
            )

    appts_lines: list[str] = []
    if asks_appointments or asks_personal:
        appts = await get_collection("appointments").find(
            {"owner_user_id": owner_user_id}
        ).sort("appointment_date", DESCENDING).to_list(length=10)
        for ap in appts:
            ap_date = ap.get("appointment_date") or ap.get("appointment_datetime") or "Not specified"
            ap_time = ap.get("appointment_time") or ""
            when_str = f"{ap_date} {ap_time}".strip()
            appts_lines.append(
                f"- [Appointment] {ap.get('doctor_name', 'Doctor')} ({ap.get('specialty') or 'General'}) "
                f"| When: {when_str} | Location: {ap.get('location') or ap.get('clinic_location') or 'Not specified'} "
                f"| Status: {ap.get('status') or 'scheduled'}"
            )

    profile_lines: list[str] = []
    if user_doc:
        raw_allergies = user_doc.get("allergies")
        raw_conditions = user_doc.get("health_conditions")
        allergies_str = (
            ", ".join(str(x) for x in raw_allergies)
            if isinstance(raw_allergies, list)
            else (str(raw_allergies).strip() if raw_allergies else "")
        )
        conditions_str = (
            ", ".join(str(x) for x in raw_conditions)
            if isinstance(raw_conditions, list)
            else (str(raw_conditions).strip() if raw_conditions else "")
        )
        if allergies_str or conditions_str or user_doc.get("blood_group"):
            profile_lines.append(
                f"- [User Health Profile] Name: {user_doc.get('full_name') or 'User'} "
                f"| Allergies: {allergies_str or 'None recorded'} "
                f"| Conditions: {conditions_str or 'None recorded'} "
                f"| Blood Group: {user_doc.get('blood_group') or 'Not specified'}"
            )

    if not matched_meds and not matched_rxs and not matched_reminders and not logs_summary_lines and not appts_lines and not profile_lines:
        return "", []

    lines: list[str] = []
    refs: list[PersonalRecordReference] = []

    lines.extend(profile_lines)

    for med in matched_meds:
        is_confirmed_rx = med.get("data_source") == "prescription_extracted"
        label = "Confirmed prescription medicine" if is_confirmed_rx else "User-entered medicine (not clinically verified)"
        parts = [
            f"- [{label}] {med.get('name', 'Unknown')}",
            f"Strength: {med.get('dosage_strength') or 'Not specified'}",
            f"Dose/Admin: {med.get('dose_per_administration') or 'Not specified'}",
            f"Pattern: {med.get('frequency_pattern') or 'Not specified'}",
            f"Frequency: {med.get('frequency') or 'Not specified'}",
            f"Food timing: {med.get('food_instructions') or 'Not specified'}",
            f"Instructions: {med.get('dosage_instructions') or 'Not specified'}",
            f"Duration: {med.get('duration') or 'Not specified'}",
            f"Status: {med.get('status') or 'Active'}",
        ]
        lines.append(" | ".join(parts))
        refs.append(
            PersonalRecordReference(
                record_type="medicine_confirmed" if is_confirmed_rx else "medicine_user_entered",
                record_id=str(med["_id"]),
                label=med.get("name") or "Medicine",
                verification_status="confirmed" if is_confirmed_rx else "user_entered",
                detail=med.get("dosage_strength") or med.get("frequency") or None,
            )
        )

    for rx in matched_rxs:
        ver_status = rx.get("verification_status", "unverified")
        is_confirmed = ver_status == "confirmed"
        fname = rx.get("original_filename", "Prescription")
        if is_confirmed:
            rev = rx.get("reviewed_extraction") or {}
            med_names = [m.get("name", "?") for m in rev.get("medicines", [])]
            lines.append(
                f"- [CONFIRMED Prescription] {fname} | Date: {rx.get('prescription_date') or 'Not specified'} "
                f"| Doctor: {rev.get('prescribing_doctor') or 'Not specified'} "
                f"| Medicines: {', '.join(med_names) if med_names else 'None recorded'}"
            )
            refs.append(
                PersonalRecordReference(
                    record_type="verified_prescription",
                    record_id=str(rx["_id"]),
                    label=fname,
                    verification_status="confirmed",
                    detail=f"{len(med_names)} confirmed medicine(s)",
                )
            )
        else:
            # NEVER surface unconfirmed OCR dosage strengths as authoritative
            lines.append(
                f"- [UNVERIFIED OCR Prescription — DO NOT treat extracted dosages as verified] "
                f"{fname} | Status: {ver_status}. Advise user to review and confirm the original document before relying on OCR text."
            )
            refs.append(
                PersonalRecordReference(
                    record_type="unverified_prescription",
                    record_id=str(rx["_id"]),
                    label=fname,
                    verification_status=ver_status,
                    detail="OCR not yet confirmed by user",
                )
            )

    for rem in matched_reminders:
        is_active = bool(rem.get("is_active", True))
        raw_times = rem.get("schedule_times") or ([rem["reminder_time"]] if rem.get("reminder_time") else [])
        times = ", ".join(str(t) for t in raw_times if t) or "Not specified"
        rem_name = rem.get("medicine_name") or rem.get("title") or "Reminder"
        food_note = rem.get("food_instructions") or "Not specified"
        end_date = rem.get("end_date") or "Ongoing / not specified"
        status_label = "Active reminder" if is_active else "Paused reminder"
        lines.append(
            f"- [{status_label}] {rem_name} "
            f"| Strength: {rem.get('dosage_strength') or 'Not specified'} "
            f"| Times: {times} "
            f"| Food instruction: {food_note} "
            f"| Recurrence: {rem.get('recurrence_type') or 'daily'} "
            f"| Ends: {end_date}"
        )
        refs.append(
            PersonalRecordReference(
                record_type="reminder_schedule",
                record_id=str(rem["_id"]),
                label=f"{rem_name} ({'Active' if is_active else 'Paused'})",
                verification_status="confirmed" if rem.get("prescription_id") else "user_entered",
                detail=f"{times} • {food_note}" if rem.get("food_instructions") else times,
            )
        )

    lines.extend(logs_summary_lines)
    lines.extend(appts_lines)

    return "\n".join(lines), refs


def _build_context_prompt(
    question: str,
    sources: list[SourceReference],
    full_texts: dict[str, str],
    personal_context: str,
    language_name: str = "English",
    recent_turns: list[dict[str, Any]] | None = None,
) -> str:
    sections: list[str] = []

    if sources:
        blocks = []
        for idx, src in enumerate(sources, start=1):
            page_str = f", p. {src.page_number}" if src.page_number else ""
            url_line = f"URL: {src.source_url}\n" if src.source_url else ""
            body_text = full_texts.get(src.chunk_id, src.excerpt)
            blocks.append(
                f"[Source {idx}{page_str}] {src.title} ({src.source_organization})\n"
                f"{url_line}"
                f"Content: {body_text}"
            )
        sections.append("General Medical Reference Context:\n" + "\n\n".join(blocks))

    if personal_context:
        sections.append(
            "Authenticated User's Saved Medication Records (private to this user only):\n"
            + personal_context
        )

    if recent_turns:
        history_lines = []
        for turn in recent_turns[-4:]:
            role = "User" if turn.get("role") == "user" else "Assistant"
            history_lines.append(f"{role}: {str(turn.get('content', ''))[:300]}")
        sections.append("Recent Conversation Context (for follow-up clarity):\n" + "\n".join(history_lines))

    lang_rule = ""
    if language_name and language_name.lower() != "english":
        lang_rule = (
            f"\nLANGUAGE INSTRUCTION: Explain your answer in {language_name}. "
            "CRITICAL: Keep ALL medicine names, generic names, units (mg, ml, mcg, IU), "
            "strengths, and numeric dosage instructions (e.g., 1-0-1, 500 mg) EXACTLY in their "
            "original form — NEVER translate a medicine name into a different medicine. "
            "CRITICAL TRANSLATION COMPLETENESS: Translate EVERY item, medicine name, reminder time "
            "(e.g., 16:17), prescription detail, missing-information warning, and safety guidance completely — "
            "NEVER summarize or drop reminder times or warnings."
        )

    return (
        "\n\n---\n\n".join(sections)
        + f"\n\nUser Question: {question}\n\n"
        "Answer using ONLY the context above. Clearly label general reference facts "
        "(citing [Source N] or [Source N, p. X]) separately from the user's own saved records."
        + lang_rule
    )


def _is_chat_candidate_model(model_id: str) -> bool:
    low = model_id.lower()
    return bool(model_id.strip()) and not any(tok in low for tok in _NON_CHAT_MODEL_TOKENS)


async def _pick_fallback_groq_model(
    client: Any,
    failed_model: str,
) -> str | None:
    """Query Groq account's available models and pick a safe chat-capable fallback."""
    try:
        listed = await client.models.list()
        available_ids = [
            m.id for m in getattr(listed, "data", [])
            if getattr(m, "id", None) and _is_chat_candidate_model(m.id) and m.id != failed_model
        ]
    except Exception:
        available_ids = []

    if not available_ids:
        for candidate in settings.groq_fallback_models_list:
            if candidate != failed_model and _is_chat_candidate_model(candidate):
                return candidate
        return None

    for preferred in settings.groq_fallback_models_list:
        if preferred in available_ids:
            return preferred
    return available_ids[0]


def get_last_used_model() -> str:
    """Return the most recent LLM model ID used for inference in this request context."""
    return _LAST_USED_MODEL_VAR.get() or settings.GROQ_MODEL


def get_last_used_provider() -> str | None:
    """Return the most recent LLM provider ('groq' or 'openrouter') used for inference."""
    return _LAST_USED_PROVIDER_VAR.get()


def get_provider_status() -> dict[str, Any]:
    """Return non-secret multi-provider configuration & runtime status."""
    return {
        "primary_provider": settings.AI_PRIMARY_PROVIDER.strip().lower() or "groq",
        "groq_configured": bool(settings.resolved_groq_api_key),
        "openrouter_configured": bool(settings.resolved_openrouter_api_key),
        "groq_model": settings.GROQ_MODEL,
        "openrouter_model": settings.OPENROUTER_MODEL,
        "last_provider": _LAST_USED_PROVIDER_VAR.get(),
        "last_model": _LAST_USED_MODEL_VAR.get(),
    }


async def call_openrouter_llm(prompt: str) -> str:
    """Call OpenRouter Chat Completions API with timeout, single fallback model, and safe error mapping."""
    _LAST_TOKEN_USAGE_VAR.set(None)
    api_key = settings.resolved_openrouter_api_key
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OpenRouter is not configured (missing OPENROUTER_API_KEY).",
        )

    import httpx

    base_url = settings.OPENROUTER_BASE_URL.strip().rstrip("/") or "https://openrouter.ai/api/v1"
    endpoint = f"{base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://meditrack.ai",
        "X-Title": "MediTrack AI",
    }
    primary_model = settings.OPENROUTER_MODEL.strip() or "meta-llama/llama-3.3-70b-instruct:free"

    async def _post_openrouter(model_name: str) -> tuple[str, str]:
        payload = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
            "max_tokens": 750,
        }
        async with httpx.AsyncClient(timeout=float(settings.OPENROUTER_TIMEOUT_SECONDS)) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)

        if resp.status_code in (401, 403):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="OpenRouter authentication failed. Verify OPENROUTER_API_KEY in backend/.env.",
            )
        if resp.status_code == 429:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="OpenRouter service is temporarily rate-limited. Please try again shortly.",
            )
        if resp.status_code in (400, 404):
            raise LookupError(f"OpenRouter model unavailable ({resp.status_code}).")
        if resp.status_code >= 500:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="OpenRouter service returned an upstream error.",
            )

        data = resp.json()
        choices = data.get("choices") or []
        content = (choices[0].get("message", {}).get("content") if choices else "") or ""
        if not content.strip():
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="OpenRouter returned an empty response.",
            )
        actual_model = str(data.get("model") or model_name).strip()
        _LAST_TOKEN_USAGE_VAR.set(extract_token_usage(data))
        return content.strip(), actual_model

    try:
        text, used_model = await _post_openrouter(primary_model)
        _LAST_USED_MODEL_VAR.set(used_model)
        _LAST_USED_PROVIDER_VAR.set("openrouter")
        return text
    except LookupError:
        for candidate in settings.openrouter_fallback_models_list[:1]:
            if candidate == primary_model:
                continue
            try:
                text, used_model = await _post_openrouter(candidate)
                _LAST_USED_MODEL_VAR.set(used_model)
                _LAST_USED_PROVIDER_VAR.set("openrouter")
                return text
            except Exception:
                break
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Configured OpenRouter model is currently unavailable.",
        )
    except HTTPException:
        raise
    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="OpenRouter request timed out. Please try again.",
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to reach OpenRouter right now.",
        ) from exc
    except Exception as exc:
        logger.warning("Unexpected OpenRouter failure (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to generate OpenRouter response at this time.",
        ) from exc


def _get_and_clear_token_usage() -> dict[str, int] | None:
    usage = _LAST_TOKEN_USAGE_VAR.get()
    _LAST_TOKEN_USAGE_VAR.set(None)
    return usage


async def call_llm_with_fallback(
    prompt: str,
    *,
    operation: str = "assistant_chat",
    extra_metadata: dict[str, Any] | None = None,
) -> tuple[str, str, str, bool]:
    """Call primary LLM provider and fall back to secondary provider only on failure if configured."""
    primary = settings.AI_PRIMARY_PROVIDER.strip().lower() or "groq"
    has_groq = bool(settings.resolved_groq_api_key)
    has_openrouter = bool(settings.resolved_openrouter_api_key)

    async def _attempt(
        provider: str,
        model_default: str,
        fallback: bool,
        fn: Any,
    ) -> tuple[str, str, str, bool]:
        _get_and_clear_token_usage()
        _LAST_USED_MODEL_VAR.set(None)
        _LAST_USED_PROVIDER_VAR.set(None)
        t0 = time.perf_counter()
        with trace_llm_generation(
            operation=operation,
            provider=provider,
            model=model_default,
            fallback=fallback,
            extra_metadata=extra_metadata,
        ) as obs_state:
            try:
                text = await fn(prompt)
                model = get_last_used_model()
                usage = _get_and_clear_token_usage()
                duration = time.perf_counter() - t0
                obs_state.model = model
                obs_state.outcome = "success"
                obs_state.usage_details = usage
                record_ai_request(
                    provider=provider,
                    model=model,
                    fallback=fallback,
                    outcome="success",
                    duration_seconds=duration,
                )
                return text, provider, model, fallback
            except Exception as exc:
                _get_and_clear_token_usage()
                duration = time.perf_counter() - t0
                obs_state.model = model_default
                obs_state.outcome = "error"
                obs_state.error_category = classify_error_category(exc)
                record_ai_request(
                    provider=provider,
                    model=model_default,
                    fallback=fallback,
                    outcome="error",
                    duration_seconds=duration,
                )
                raise

    if primary == "openrouter":
        try:
            return await _attempt("openrouter", settings.OPENROUTER_MODEL, False, call_openrouter_llm)
        except HTTPException as primary_exc:
            if has_groq:
                logger.info("Primary provider OpenRouter failed (%s); falling back to Groq.", primary_exc.status_code)
                return await _attempt("groq", settings.GROQ_MODEL, True, call_groq_llm)
            raise
    else:
        try:
            return await _attempt("groq", settings.GROQ_MODEL, False, call_groq_llm)
        except HTTPException as primary_exc:
            if has_openrouter:
                logger.info("Primary provider Groq failed (%s); falling back to OpenRouter.", primary_exc.status_code)
                return await _attempt("openrouter", settings.OPENROUTER_MODEL, True, call_openrouter_llm)
            raise


async def call_groq_llm(prompt: str) -> str:
    """Call Groq Cloud API with timeout, model-availability fallback, and safe error mapping."""
    _LAST_TOKEN_USAGE_VAR.set(None)
    api_key = settings.resolved_groq_api_key
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI assistant is not configured (missing GROQ_API_KEY).",
        )

    try:
        from groq import (
            APIConnectionError,
            APITimeoutError,
            AsyncGroq,
            AuthenticationError,
            BadRequestError,
            GroqError,
            NotFoundError,
            PermissionDeniedError,
            RateLimitError,
        )
    except ImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Groq client library is not installed.",
        ) from exc

    configured_model = settings.GROQ_MODEL.strip() or "llama-3.3-70b-versatile"
    cache_key = (hash(api_key), configured_model)
    target_model = _MODEL_RESOLUTION_CACHE.get(cache_key, configured_model)

    client = AsyncGroq(
        api_key=api_key,
        timeout=settings.GROQ_TIMEOUT_SECONDS,
    )

    async def _complete(model_name: str) -> str:
        completion = await client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            max_tokens=700,
        )
        content = completion.choices[0].message.content or ""
        if not content.strip():
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="AI provider returned an empty response.",
            )
        _LAST_TOKEN_USAGE_VAR.set(extract_token_usage(completion))
        return content.strip()

    try:
        text = await _complete(target_model)
        _LAST_USED_MODEL_VAR.set(target_model)
        _LAST_USED_PROVIDER_VAR.set("groq")
        return text
    except (NotFoundError, BadRequestError) as exc:
        status_code = getattr(exc, "status_code", None)
        err_msg = str(exc).lower()
        is_model_err = isinstance(exc, NotFoundError) or "model" in err_msg or "decommissioned" in err_msg
        if is_model_err:
            fallback_model = await _pick_fallback_groq_model(client, target_model)
            if fallback_model:
                logger.info(
                    "Configured Groq model unavailable (%s); falling back to %s.",
                    status_code,
                    fallback_model,
                )
                try:
                    text = await _complete(fallback_model)
                    _MODEL_RESOLUTION_CACHE[cache_key] = fallback_model
                    _LAST_USED_MODEL_VAR.set(fallback_model)
                    _LAST_USED_PROVIDER_VAR.set("groq")
                    return text
                except Exception as retry_exc:
                    logger.warning("Groq fallback model call failed (%s).", type(retry_exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Configured AI model is currently unavailable for this account.",
        ) from exc
    except (AuthenticationError, PermissionDeniedError) as exc:
        logger.warning("Groq authentication/permission failure (%s).", getattr(exc, "status_code", 401))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI provider authentication failed. Verify the backend Groq API key configuration.",
        ) from exc
    except RateLimitError as exc:
        logger.warning("Groq API rate limit encountered.")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI service is temporarily rate-limited. Please try again shortly.",
        ) from exc
    except APITimeoutError as exc:
        logger.warning("Groq API request timed out after %ss.", settings.GROQ_TIMEOUT_SECONDS)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="AI service request timed out. Please try again.",
        ) from exc
    except APIConnectionError as exc:
        logger.warning("Unable to reach Groq API endpoint (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to reach the Groq AI service. Check network connectivity and try again.",
        ) from exc
    except GroqError as exc:
        logger.warning("Groq API error occurred (%s).", getattr(exc, "status_code", "unknown"))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to generate AI response at this time.",
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Unexpected AI provider failure (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to generate AI response at this time.",
        ) from exc


async def ask_assistant(
    owner_user_id: str,
    payload: ChatRequest,
) -> ChatResponse:
    """Run grounded RAG + owner-scoped medication context with safety guardrails."""
    sources: list[SourceReference] = []
    full_texts: dict[str, str] = {}
    personal_context = ""
    personal_refs: list[PersonalRecordReference] = []

    recent_turns: list[dict[str, Any]] = []
    if payload.conversation_id:
        try:
            conv_oid = _parse_object_id(payload.conversation_id)
            prev_conv = await get_collection("chat_history").find_one(
                {"_id": conv_oid, "owner_user_id": owner_user_id},
                {"messages": {"$slice": -8}},
            )
            if prev_conv and isinstance(prev_conv.get("messages"), list):
                recent_turns = prev_conv["messages"]
        except HTTPException:
            recent_turns = []

    from app.schemas.profile import SUPPORTED_LANGUAGES

    lang_code = (payload.language or "en").strip().lower()
    lang_name = SUPPORTED_LANGUAGES.get(lang_code, "English")
    used_provider: str | None = None
    used_model: str | None = None
    fallback_used = False

    if _EMERGENCY_SYMPTOM_PATTERN.search(payload.question):
        answer = EMERGENCY_GUIDANCE_BY_LANG.get(lang_code, EMERGENCY_GUIDANCE_BY_LANG["en"])
        insufficient = False
    elif _is_unsafe_clinical_request(payload.question):
        answer = SAFETY_REFUSAL_BY_LANG.get(lang_code, SAFETY_REFUSAL_MESSAGE)
        insufficient = False
    elif _is_greeting_or_smalltalk(payload.question):
        greeting_prompt = (
            f"User message: {payload.question}\n\n"
            f"Respond warmly and concisely in {lang_name} as MediTrack AI's educational medicine assistant. "
            "Briefly offer to help explain medicine instructions, check their saved medicines/reminders, or clarify general guidance. "
            "Do not invent any medical facts."
        )
        answer, used_provider, used_model, fallback_used = await call_llm_with_fallback(
            greeting_prompt,
            operation="assistant_greeting",
            extra_metadata={"language_code": lang_code},
        )
        insufficient = False
    else:
        retrieved = await retrieve_relevant_sources(payload.question)
        if isinstance(retrieved, tuple):
            sources, full_texts = retrieved
        else:
            sources = list(retrieved)
            full_texts = {s.chunk_id: s.excerpt for s in sources}

        personal_context, personal_refs = await build_personal_medication_context(
            owner_user_id,
            payload.question,
            recent_turns=recent_turns,
        )

        saved_meds_docs = await get_collection("medicines").find(
            {"owner_user_id": owner_user_id},
            {"name": 1},
        ).to_list(length=50)
        saved_med_names = [str(m.get("name") or "").strip() for m in saved_meds_docs if m.get("name")]

        med_sources, med_texts, med_lookup_note = await _resolve_medicine_context(
            payload.question,
            recent_turns,
            saved_med_names,
        )
        if med_sources:
            sources.extend(med_sources)
            full_texts.update(med_texts)
        if med_lookup_note:
            personal_context = (personal_context + "\n" + med_lookup_note).strip()

        is_followup = _is_followup_transform(payload.question, recent_turns)

        if not sources and not personal_context and not is_followup:
            if _references_personal_records(payload.question):
                answer = (
                    "You currently have no saved medicines, prescriptions, reminders, logs, or appointments in your account, "
                    "and no additional reference document matched your question."
                )
            else:
                answer = INSUFFICIENT_EVIDENCE_BY_LANG.get(lang_code, INSUFFICIENT_EVIDENCE_MESSAGE)
            insufficient = True
        else:
            prompt = _build_context_prompt(
                payload.question,
                sources,
                full_texts,
                personal_context,
                language_name=lang_name,
                recent_turns=recent_turns,
            )
            answer, used_provider, used_model, fallback_used = await call_llm_with_fallback(
                prompt,
                operation="assistant_chat",
                extra_metadata={
                    "rag_mode": "lexical" if not settings.use_vector_rag else "vector",
                    "source_count": len(sources),
                    "has_personal_context": bool(personal_context),
                    "language_code": lang_code,
                },
            )
            insufficient = False

    now = datetime.now(UTC)
    user_msg = ChatMessage(
        role="user",
        content=payload.question,
        sources=[],
        personal_records=[],
        insufficient_evidence=False,
        created_at=now,
    ).model_dump()
    assistant_msg = ChatMessage(
        role="assistant",
        content=answer,
        sources=sources,
        personal_records=personal_refs,
        insufficient_evidence=insufficient,
        created_at=now,
    ).model_dump()

    history_col = get_collection("chat_history")

    if payload.conversation_id:
        conv_oid = _parse_object_id(payload.conversation_id)
        updated = await history_col.find_one_and_update(
            {"_id": conv_oid, "owner_user_id": owner_user_id},
            {
                "$push": {"messages": {"$each": [user_msg, assistant_msg]}},
                "$set": {"updated_at": now},
            },
            return_document=ReturnDocument.AFTER,
        )
        if updated is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found.",
            )
        conversation_id = str(updated["_id"])
    else:
        title = payload.question[:80].strip()
        conv_doc: dict[str, Any] = {
            "owner_user_id": owner_user_id,
            "title": title,
            "messages": [user_msg, assistant_msg],
            "created_at": now,
            "updated_at": now,
        }
        ins = await history_col.insert_one(conv_doc)
        conversation_id = str(ins.inserted_id)

    return ChatResponse(
        conversation_id=conversation_id,
        question=payload.question,
        answer=answer,
        sources=sources,
        personal_records=personal_refs,
        used_personal_context=bool(personal_refs),
        insufficient_evidence=insufficient,
        provider=used_provider,
        model=used_model,
        fallback_used=fallback_used,
    )


async def list_conversations(
    owner_user_id: str,
) -> list[ConversationSummaryResponse]:
    """List conversations belonging to the authenticated user (newest first)."""
    cursor = get_collection("chat_history").find(
        {"owner_user_id": owner_user_id},
    ).sort("updated_at", DESCENDING)
    docs = await cursor.to_list(length=None)
    return [
        ConversationSummaryResponse(
            id=str(doc["_id"]),
            owner_user_id=doc["owner_user_id"],
            title=doc["title"],
            message_count=len(doc.get("messages", [])),
            created_at=doc["created_at"],
            updated_at=doc["updated_at"],
        )
        for doc in docs
    ]


async def get_conversation(
    owner_user_id: str,
    conversation_id: str,
) -> ConversationDetailResponse:
    """Retrieve a single conversation owned by the authenticated user."""
    conv_oid = _parse_object_id(conversation_id)
    doc = await get_collection("chat_history").find_one(
        {"_id": conv_oid, "owner_user_id": owner_user_id},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )
    return ConversationDetailResponse(
        id=str(doc["_id"]),
        owner_user_id=doc["owner_user_id"],
        title=doc["title"],
        messages=[ChatMessage(**m) for m in doc.get("messages", [])],
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


async def delete_conversation(
    owner_user_id: str,
    conversation_id: str,
) -> None:
    """Delete a conversation owned by the authenticated user."""
    conv_oid = _parse_object_id(conversation_id)
    result = await get_collection("chat_history").delete_one(
        {"_id": conv_oid, "owner_user_id": owner_user_id},
    )
    if result.deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )


async def submit_feedback(
    owner_user_id: str,
    payload: FeedbackRequest,
) -> FeedbackResponse:
    """Store user feedback for a conversation owned by the authenticated user."""
    conv_oid = _parse_object_id(payload.conversation_id)
    exists = await get_collection("chat_history").find_one(
        {"_id": conv_oid, "owner_user_id": owner_user_id},
        {"_id": 1},
    )
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )

    now = datetime.now(UTC)
    doc: dict[str, Any] = {
        "owner_user_id": owner_user_id,
        "conversation_id": payload.conversation_id,
        "rating": payload.rating,
        "helpful": payload.helpful,
        "comment": payload.comment.strip() if payload.comment else None,
        "created_at": now,
    }
    res = await get_collection("assistant_feedback").insert_one(doc)
    return FeedbackResponse(
        id=str(res.inserted_id),
        owner_user_id=owner_user_id,
        conversation_id=payload.conversation_id,
        rating=payload.rating,
        helpful=payload.helpful,
        comment=doc["comment"],
        created_at=now,
    )
