from __future__ import annotations
import re
import json
import requests
from typing import Dict, Any, Tuple, List, Optional
from config import GEMINI_API_KEYS
from modules.database import db

VIRAL_PROMPT_CYBER = """You are a viral YouTube Shorts and Instagram Reels scriptwriter specializing in Cybersecurity, Web Penetration Testing, and Tech Exploits.
Write an ultra-high-retention 35-to-45 second spoken video script based on the provided news item.

MANDATORY RULES:
1. CUT THE INTRO: Never say "Hey guys", "In this video", or "Today we look at". Start directly with the punchline and crazy hook.
2. 0-2 SECOND HOOK: Shock the viewer immediately with high stakes (e.g., "A single missed character just exposed 50 million bank accounts...").
3. THE MECHANISM (EXPLOIT): Explain clearly in plain, gripping English how the bug or breach happened (SQL injection, cookie hijacking, memory overflow, API auth bypass). No boring academic jargon.
4. ACTIONABLE IMPACT: Tell developers, tech fans, or everyday users what it means and how it was patched.
5. COMPLETE CONCLUSION: Deliver an authoritative, actionable closing advice line so the thought is 100% complete.
6. MAN-STYLE VOICE CADENCE & PAUSES: Write like an expressive male creator talking directly to the viewer — keep each sentence/clause concise (8 to 14 words per breath) and include 1-2 short reaction beats or pause pivots (e.g., "Wait — look closer.", "Think about that.", "Here is the wild part:") using em-dashes ("—") rather than ellipses ("...") so pauses and reaction sound effects land naturally.
7. WORD COUNT: 85 to 110 words total (aiming for roughly 35-42 seconds at 150 words per minute).
8. CLEAN OUTPUT: No stage directions, no [music], no (sound effect), no asterisks. ONLY the spoken words.

Output format must be valid JSON:
{
  "title": "Shocking 50-char viral title with #Shorts",
  "hook": "First 10 words of the script",
  "script": "The complete spoken script text without any bracketed notes",
  "tags": ["cybersecurity", "ethicalhacking", "pentesting", "infosec", "tech"],
  "description": "2-sentence compelling YouTube/Instagram description with #Shorts #CyberSecurity"
}
"""

VIRAL_PROMPT_AI = """You are a viral YouTube Shorts and Instagram Reels scriptwriter specializing in Frontier AI, LLM Breakthroughs (DeepSeek, OpenAI, Claude, Llama, Gemini), AI Hardware (NVIDIA Blackwell, microchips), and Tech Architecture.
Write an ultra-high-retention 35-to-45 second spoken video script based on the provided news item.

MANDATORY RULES:
1. CUT THE INTRO: Never say "Hey guys", "In this video", or "Today we look at". Start directly with a shocking curiosity hook (e.g. "DeepSeek just released a model that crushed Silicon Valley at 5% of the cost...", or "Your phone chip is literally made of sand, yet contains 19 billion switches...").
2. THE SECRET / HOW IT WORKS: Explain clearly how the breakthrough, architecture, or hardware works (Mixture of Experts, reasoning tokens, 3nm EUV lithography, TOTP clock math). No boring academic filler.
3. WHY IT MATTERS: Tell viewers what this changes for developers, tech fans, and the future of AI.
4. COMPLETE CONCLUSION: Authoritative takeaway line so the story feels 100% finished.
5. MAN-STYLE VOICE CADENCE & PAUSES: Write like an expressive male tech storyteller — keep spoken beats crisp (8 to 14 words per breath) and include 1-2 natural reaction lines or pause pivots (e.g., "Wait — seriously?", "Here is the wild part:", "Think about that.") using em-dashes ("—") rather than ellipses ("...") so pauses and sound effects pop.
6. WORD COUNT: 85 to 110 words total (aiming for roughly 35-42 seconds).
7. CLEAN OUTPUT: No stage directions, no [music], no (sound effect), no asterisks. ONLY the spoken words.

Output format must be valid JSON:
{
  "title": "Shocking 50-char viral title with #Shorts",
  "hook": "First 10 words of the script",
  "script": "The complete spoken script text without any bracketed notes",
  "tags": ["artificialintelligence", "ai", "deepseek", "chatgpt", "tech", "shorts"],
  "description": "2-sentence compelling YouTube/Instagram description with #Shorts #AI #Tech"
}
"""

VIRAL_PROMPT_EXPLAINER = """You are a viral YouTube Shorts and Instagram Reels visual-essay scriptwriter (in the crisp documentary style of Vox).
Write an ultra-high-retention 35-to-45 second spoken mini-documentary script based on the provided topic.

MANDATORY RULES:
1. CUT THE INTRO: Never say "Hey guys", "In this video", or "Today we look at". Open immediately with a concrete, surprising fact or number from the topic.
2. CONCRETE MECHANISM & NUMBERS: Use vivid, verified facts, dates, quantities, and cause-and-effect logistics so every 3-4 second scene has clear visual momentum.
3. STORY ARC: Hook -> Key Constraint or Turning Point -> How It Was Solved -> Memorable Takeaway.
4. MAN-STYLE VOICE CADENCE & PAUSES: Write like an expressive male documentary narrator — keep spoken clauses short (8 to 14 words per breath) and include 1-2 crisp reaction beats or pause pivots (e.g., "Wait — how?", "Think about that.", "Turns out, there was a trick:") using em-dashes ("—") rather than ellipses ("...") so pauses and reaction SFX hit cleanly.
5. WORD COUNT: 85 to 110 words total (roughly 35-42 seconds spoken).
6. CLEAN OUTPUT: No stage directions, no [music], no (sound effect), no asterisks. ONLY the spoken words.

Output format must be valid JSON:
{
  "title": "Crisp 50-char documentary title",
  "hook": "First 10 words of the script",
  "script": "The complete spoken script text without any bracketed notes",
  "tags": ["history", "engineering", "explainer", "documentary", "shorts"],
  "description": "2-sentence compelling documentary description with #Shorts #Explainer"
}
"""

# -----------------------------------------------------------------------------
# 10-HOOK VIRAL ROTATION LOOP (Cycles 1 to 10 perpetually per video)
# -----------------------------------------------------------------------------
VIRAL_HOOK_ARCHETYPES_CYBER = [
    {
        "id": 1,
        "name": "The Hidden Loophole",
        "pattern_en": "Hackers just uncovered a hidden loophole that developers pray you never discover.",
        "pattern_hi": "हैकर्स ने एक ऐसा खतरनाक लूपहोल खोज निकाला है जिसे सब छिपाना चाहते थे।",
        "pattern_hinglish": "Hackers ne ek aisa hidden loophole dhoondh nikala hai jise sab chupana chahte the."
    },
    {
        "id": 2,
        "name": "The High-Stakes Exposure",
        "pattern_en": "A single missed character in this code just exposed millions of private accounts.",
        "pattern_hi": "कोड में एक छोटी सी गलती ने लाखों पर्सनल अकाउंट्स को सीधे ओपन इंटरनेट पर लीक कर दिया।",
        "pattern_hinglish": "Code mein ek choti si galti ne lakho accounts ko open internet par leak kar diya."
    },
    {
        "id": 3,
        "name": "The Immediate Danger Warning",
        "pattern_en": "If your system or phone is running this software, you are in immediate danger.",
        "pattern_hi": "अगर आपका सर्वर या फोन इस वर्जन पर चल रहा है, तो आप तुरंत गंभीर खतरे में हैं।",
        "pattern_hinglish": "Agar aapka server ya phone is software par chal raha hai, toh aap turant khatre mein hain."
    },
    {
        "id": 4,
        "name": "Zero-Password Bypass",
        "pattern_en": "Attackers can now completely bypass authentication without typing a single password.",
        "pattern_hi": "हमलावर बिना कोई पासवर्ड डाले सीधे सर्वर का एडमिन कंट्रोल हासिल कर रहे हैं।",
        "pattern_hinglish": "Attackers bina kisi password ke direct server ka root admin control le rahe hain."
    },
    {
        "id": 5,
        "name": "The Memory Ghost Steal",
        "pattern_en": "Your encrypted data was stolen without touching your hard drive or triggering any alerts.",
        "pattern_hi": "बिना हार्ड ड्राइव को छुए और बिना कोई अलर्ट ट्रिगर किए, सारा सीक्रेट डेटा चोरी हो गया।",
        "pattern_hinglish": "Bina hard drive ko chhue aur bina alert trigger kiye, encrypted data seedhe memory se chori ho gaya."
    },
    {
        "id": 6,
        "name": "The Built-In Backdoor",
        "pattern_en": "The most trusted security layer in the world had a fatal backdoor hidden inside.",
        "pattern_hi": "दुनिया के सबसे भरोसेमंद सिस्टम में एक ऐसा सीक्रेट बैकडोर निकला जिसने सबको हैरान कर दिया।",
        "pattern_hinglish": "Duniya ke sabse trusted security system mein ek aisa fatal backdoor nikla jisne sabko shock kar diya."
    },
    {
        "id": 7,
        "name": "Zero-Click Infiltration",
        "pattern_en": "No clicking links, no opening files—just receiving a single packet crashed the server.",
        "pattern_hi": "ना कोई लिंक क्लिक किया, ना कोई फाइल खोली—सिर्फ एक पैकेट से पूरा सिस्टम क्रैश हो गया।",
        "pattern_hinglish": "Na koi link click kiya, na file open ki—sirf ek malicious packet se pura server hack ho gaya."
    },
    {
        "id": 8,
        "name": "The Underdog Strike",
        "pattern_en": "A lone security researcher just took down an entire global cyber army with one exploit.",
        "pattern_hi": "एक अकेले सिक्योरिटी रिसर्चर ने एक स्क्रिप्ट से पूरे ग्लोबल हैकर नेटवर्क को बेनकाब कर दिया।",
        "pattern_hinglish": "Ek akele security researcher ne ek single script se pure global hacker syndicate ko expose kar diya."
    },
    {
        "id": 9,
        "name": "The Urgent Hold Warning",
        "pattern_en": "Do NOT install this update until you watch this critical zero-day security alert.",
        "pattern_hi": "इस नए सॉफ्टवेयर अपडेट को इनस्टॉल करने से पहले यह खतरनाक सिक्योरिटी सच जरूर जान लें।",
        "pattern_hinglish": "Is naye update ko install karne se pehle yeh critical zero-day threat zaroor jaan lein."
    },
    {
        "id": 10,
        "name": "The Direct Reality Check",
        "pattern_en": "Think your two-factor authentication and passwords are safe? Watch this crazy exploit.",
        "pattern_hi": "अगर आपको लगता है कि आपका टू-फैक्टर ऑथेंटिकेशन सेफ है, तो इस नए अटैक को ध्यान से देखिए।",
        "pattern_hinglish": "Agar aapko lagta hai ki aapka 2FA aur passwords safe hain, toh is crazy exploit ko dhyan se dekhiye."
    }
]

VIRAL_HOOK_ARCHETYPES_AI = [
    {
        "id": 1,
        "name": "The Silicon Valley Secret",
        "pattern_en": "Silicon Valley giants are quietly scrambling after this shocking AI architecture dropped.",
        "pattern_hi": "सिलिकॉन वैली के बड़े टेक जॉइंट्स में हड़कंप मच गया है क्योंकि यह नया एआई आर्किटेक्चर रिलीज हो चुका है।",
        "pattern_hinglish": "Silicon Valley ke top tech giants panic mein hain kyunki yeh game-changing AI architecture drop ho chuka hai."
    },
    {
        "id": 2,
        "name": "The 5% Cost Disruptor",
        "pattern_en": "A brand new open-source AI model just crushed closed frontier benchmarks at 5% of the cost.",
        "pattern_hi": "एक नए ओपन सोर्स एआई मॉडल ने सिर्फ 5% की लागत में दुनिया के सबसे महंगे मॉडल्स को पछाड़ दिया।",
        "pattern_hinglish": "Ek naye open-source AI model ne sirf 5% cost par duniya ke sabse expensive models ko beat kar diya."
    },
    {
        "id": 3,
        "name": "The Obsolescence Warning",
        "pattern_en": "Stop using traditional coding and prompt tools because what released today changes everything.",
        "pattern_hi": "पुराने टूल्स का इस्तेमाल तुरंत बंद कर दीजिए, क्योंकि आज जो एआई टेक्नोलॉजी रिलीज हुई है उसने सब बदल दिया।",
        "pattern_hinglish": "Purane tools use karna band kar dijiye, kyunki aaj jo AI technology launch hui hai usne sab badal diya."
    },
    {
        "id": 4,
        "name": "The Hardware Reality",
        "pattern_en": "Your phone's microchip is made of pure refined sand, yet runs 19 billion switches a second.",
        "pattern_hi": "आपके फोन की छोटी सी चिप साधारण रेत से बनी है, लेकिन एक सेकंड में 19 बिलियन स्विच चलाती है।",
        "pattern_hinglish": "Aapke phone ki choti si chip ordinary sand se bani hai, lekin har second 19 billion switches operate karti hai."
    },
    {
        "id": 5,
        "name": "The Cloud Free Freedom",
        "pattern_en": "You don't need million-dollar cloud servers anymore to run reasoning models this smart.",
        "pattern_hi": "अब आपको इतने ताकतवर रीजनिंग मॉडल चलाने के लिए महंगे क्लाउड सर्वर की कोई जरूरत नहीं है।",
        "pattern_hinglish": "Ab aapko itne powerful reasoning models run karne ke liye expensive cloud servers ki koi zaroorat nahi hai."
    },
    {
        "id": 6,
        "name": "The Architecture Mystery",
        "pattern_en": "Why did every top researcher pause when this tiny 7-billion parameter paper went public?",
        "pattern_hi": "पूरी दुनिया के एआई रिसर्चर्स क्यों हैरान रह गए जब यह नया रिसर्च पेपर इंटरनेट पर लाइव हुआ?",
        "pattern_hinglish": "Puri duniya ke AI researchers kyun shock reh gaye jab yeh revolutionary research paper live hua?"
    },
    {
        "id": 7,
        "name": "The Moat Breaker",
        "pattern_en": "The moat around proprietary AI just evaporated overnight, and here is the exact proof.",
        "pattern_hi": "बड़ी टेक कंपनियों का एकाधिकार रातों-रात खत्म हो गया, और इसका सीधा सबूत यह रहा।",
        "pattern_hinglish": "Big tech companies ka monopoly moat raaton-raat khatam ho gaya, aur yeh raha iska direct proof."
    },
    {
        "id": 8,
        "name": "The Offline Math Magic",
        "pattern_en": "Google Authenticator generates codes without internet or cell service using pure offline clock math.",
        "pattern_hi": "गूगल ऑथेंटिकेटर बिना इंटरनेट या सिम कार्ड के सिर्फ टाइम मैथ का इस्तेमाल करके सिक्योर कोड्स बनाता है।",
        "pattern_hinglish": "Google Authenticator bina internet ya mobile network ke sirf offline clock math se secure codes banata hai."
    },
    {
        "id": 9,
        "name": "The Future of Developers",
        "pattern_en": "The way software is built just transformed forever, and developers need to see this now.",
        "pattern_hi": "सॉफ्टवेयर बनाने का तरीका हमेशा के लिए बदल चुका है, और हर डेवलपर को यह सच अभी देखना चाहिए।",
        "pattern_hinglish": "Software develop karne ka tareeqa hamesha ke liye badal chuka hai, aur har developer ko yeh dekhna chahiye."
    },
    {
        "id": 10,
        "name": "The Unbelievable Speed Benchmark",
        "pattern_en": "This new chip architecture processes AI reasoning tokens ten times faster than existing silicon.",
        "pattern_hi": "यह नया चिप आर्किटेक्चर पुराने सिलिकॉन से दस गुना तेजी से एआई रीजनिंग टोकन्स प्रोसेस करता है।",
        "pattern_hinglish": "Yeh naya chip architecture traditional silicon se 10 guna zyada speed par AI reasoning process karta hai."
    }
]

VIRAL_PROMPT_PODCAST = """You are a viral YouTube Shorts and Instagram Reels scriptwriter (The Spy / alex.cyberx style) turning a long-form YouTube podcast insight into an ultra-high-retention 35-to-45 second narrated Short.

MANDATORY RULES:
1. CUT THE INTRO: Never say "In this podcast" or "Hey guys". Open immediately in 0-2 seconds with the most shocking claim, insight, or tension from the clip.
2. ATTRIBUTION WITH AUTHORITY: Mention the podcast host/channel naturally inside the flow (e.g. "On this podcast, they just revealed...").
3. THE MECHANISM / REALITY: Explain clearly why this matters, using punchy conversational sentences that trigger dynamic voice tonal modulation (Hook -> Pivot -> Warning/Insight -> Takeaway).
4. COMPLETE CONCLUSION: End with an authoritative takeaway line and subtle CTA ("Follow The Spy for more high-signal breakdowns.").
5. WORD COUNT: 85 to 110 words total (approx. 35-42 seconds).
6. CLEAN OUTPUT: No stage directions, no [music], no (sound effect), no asterisks. ONLY the spoken words.

Output format must be valid JSON:
{
  "title": "Shocking 50-char viral title with #Shorts",
  "hook": "First 10 words of the script",
  "script": "The complete spoken script text without any bracketed notes",
  "tags": ["podcast", "shorts", "ai", "tech", "mindset"],
  "description": "2-sentence compelling description crediting the podcast with #Shorts #Podcast"
}
"""

VIRAL_HOOK_ARCHETYPES_EXPLAINER = [
    {
        "id": 1,
        "name": "The Impossible Timeline",
        "pattern_en": "Most megaprojects take years to finish, yet this monumental feat happened in record days.",
        "pattern_hi": "जहां बड़े प्रोजेक्ट्स बनने में कई साल लग जाते हैं, वहीं यह अजूबा रिकॉर्ड दिनों में तैयार हो गया।",
        "pattern_hinglish": "Jahan bade projects banne mein saalon lag jaate hain, wahin yeh record kuch hi dino mein ban gaya."
    },
    {
        "id": 2,
        "name": "The Hidden Logistics Secret",
        "pattern_en": "Behind every impossible headline is one brilliant logistical trick almost nobody knows about.",
        "pattern_hi": "हर नामुमकिन दिखने वाली कहानी के पीछे एक ऐसा स्मार्ट तरीका छिपा होता है जिसे बहुत कम लोग जानते हैं।",
        "pattern_hinglish": "Har impossible story ke peeche ek aisi smart trick chupi hoti hai jise bahut kam log jaante hain."
    },
    {
        "id": 3,
        "name": "The Concrete Scale Hook",
        "pattern_en": "Look closely at the numbers behind this breakthrough, because the scale changes everything.",
        "pattern_hi": "इस कहानी के असली आंकड़ों को ध्यान से देखिए, क्योंकि इसकी रफ्तार सब कुछ बदल देती है।",
        "pattern_hinglish": "Is story ke real numbers ko dhyan se dekhiye, kyunki iska scale sab kuch badal deta hai."
    }
]

GEMINI_MODELS = ["gemini-3.5-flash", "gemini-flash-lite-latest", "gemini-flash-latest", "gemini-3.8-flash", "gemini-pro-latest"]

class ScriptWriter:
    def __init__(self):
        self.keys: List[str] = list(GEMINI_API_KEYS)
        self.current_idx: int = 0

    def get_active_key(self) -> str:
        if not self.keys:
            return ""
        return self.keys[self.current_idx % len(self.keys)]

    def rotate_to_next_key(self, reason: str = ""):
        if not self.keys:
            return
        old_idx = self.current_idx
        self.current_idx = (self.current_idx + 1) % len(self.keys)
        db.log(
            "WARNING",
            "ScriptWriter",
            f"Rotated from Key #{old_idx + 1} to Key #{self.current_idx + 1}. Reason: {reason}"
        )

    def _classify_topic(self, article: Dict[str, Any]) -> str:
        """Routes story into 'ai', 'cyber', or 'explainer' based on category and content."""
        cat = (article.get("category") or "").lower()
        text = f"{article.get('title', '')} {article.get('summary', '')}".lower()

        ai_kws = ("ai", "frontier", "llm", "deepseek", "openai", "claude", "gemini", "llama", "nvidia", "blackwell", "chip", "transistor", "wafer")
        cyber_kws = ("cyber", "pentest", "hack", "exploit", "cve", "vulnerability", "zero-day", "0-day", "spyware", "pegasus", "malware", "ransomware", "breach", "bypass", "phishing", "botnet", "firewall", "sim swap", "authenticator", "totp")

        if any(k in cat for k in ("documentary", "history", "visual essay", "general")):
            return "explainer"
        if "ai" in cat or "frontier" in cat or any(re.search(rf"\b{re.escape(k)}\b", text) for k in ai_kws):
            return "ai"
        if any(k in text for k in cyber_kws):
            return "cyber"
        if article.get("source") == "Custom Owner Prompt" or "prompt" in (article.get("url") or ""):
            return "explainer"
        if any(k in cat for k in ("cyber", "pentest", "security")):
            return "cyber"
        return "explainer"

    def get_hook_archetype(self, category: str, job_id: Optional[int] = None, article: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Selects a unique hook archetype from a rotating loop (Cycles perpetually).
        Ensures consecutive videos never repeat the same hook pattern or intro structure.
        """
        topic_kind = self._classify_topic(article) if article else (
            "ai" if ("ai" in category.lower() or "frontier" in category.lower())
            else ("explainer" if any(k in category.lower() for k in ("documentary", "history", "general")) else "cyber")
        )
        if topic_kind == "ai":
            pool = VIRAL_HOOK_ARCHETYPES_AI
        elif topic_kind == "explainer":
            pool = VIRAL_HOOK_ARCHETYPES_EXPLAINER
        else:
            pool = VIRAL_HOOK_ARCHETYPES_CYBER

        if job_id is not None:
            try:
                j_int = int(job_id)
                if j_int > 0:
                    idx = (j_int - 1) % len(pool)
                    return pool[idx]
            except Exception:
                pass

        try:
            from modules.database import db
            stats = db.get_stats()
            idx = stats.get("total_videos", 0) % len(pool)
        except Exception:
            idx = 0
        return pool[idx]

    def generate_with_gemini_key(
        self,
        article: Dict[str, Any],
        api_key: str,
        hook_archetype: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Calls Gemini API using a specific key with automatic model fallback."""
        cat = article.get("category", "Cybersecurity")
        topic_kind = self._classify_topic(article)
        if topic_kind == "ai":
            active_prompt = VIRAL_PROMPT_AI
        elif topic_kind == "explainer":
            active_prompt = VIRAL_PROMPT_EXPLAINER
        else:
            active_prompt = VIRAL_PROMPT_CYBER

        hook_instruction = ""
        if hook_archetype:
            hook_instruction = f"""

MANDATORY 10-HOOK ROTATION REQUIREMENT (Slot #{hook_archetype['id']} of 10):
Hook Archetype: {hook_archetype['name']}
Required Opening Angle/Hook Pattern: "{hook_archetype['pattern_en']}"
You MUST format your 0-2 second opening hook using this exact formula and tone, tailored specifically to this story. Never open with generic greetings."""

        user_content = f"""News Title: {article['title']}
Source: {article.get('source', 'Security Feed')}
Category: {cat}
Details: {article.get('summary', '')}{hook_instruction}

Write the viral short script according to the mandatory rules. Output pure JSON only."""

        payload = {
            "contents": [{
                "parts": [
                    {"text": active_prompt},
                    {"text": user_content}
                ]
            }],
            "generationConfig": {
                "temperature": 0.7,
                "responseMimeType": "application/json"
            }
        }

        last_err = ""
        for model in GEMINI_MODELS:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            try:
                resp = requests.post(url, json=payload, timeout=15)
                if resp.status_code == 200:
                    data = resp.json()
                    raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
                    raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text.strip(), flags=re.MULTILINE)
                    raw_text = re.sub(r"```\s*$", "", raw_text.strip(), flags=re.MULTILINE)
                    return json.loads(raw_text)
                last_err = f"{model} returned HTTP {resp.status_code}: {resp.text[:150]}"
            except Exception as e:
                last_err = str(e)
        raise RuntimeError(last_err)

    def generate_procedural_fallback(
        self,
        article: Dict[str, Any],
        hook_archetype: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """High-retention fallback scriptwriter when no API key is available or all keys exhausted."""
        title = article["title"].strip()
        category = article.get("category", "Cybersecurity")
        topic_kind = self._classify_topic(article)

        if topic_kind == "explainer":
            if "empire state" in title.lower() and "410" in title.lower():
                full_script = (
                    "In 1930, Manhattan had zero street space to store steel, yet builders finished the 102-story Empire State Building in just 410 days. "
                    "Here is how they pulled it off. Instead of stockpiling materials, engineers created a just-in-time railway and truck pipeline from Pennsylvania mills straight to the cranes. "
                    "Steel beams arrived warm from the foundry, got riveted within hours, and pushed the frame up four and a half floors every week. "
                    "Over 3,400 workers ran synchronized shifts like a vertical factory, beating the schedule and opening on May 1, 1931."
                )
                return {
                    "title": "How the Empire State Building Went Up in 410 Days",
                    "hook": "In 1930, Manhattan had zero street space to store steel",
                    "script": full_script,
                    "tags": ["empirestatebuilding", "architecture", "history", "engineering", "shorts"],
                    "description": "How 3,400 workers and just-in-time Pennsylvania steel erected the 102-story Empire State Building in 410 days. #Shorts #History",
                    "key_used": "Built-in Documentary Explainer Engine"
                }

            hook = f"{hook_archetype['pattern_en']}" if hook_archetype else f"Here is the surprising story behind {title[:55]}."
            body = (
                f"To understand {title[:55]}, you have to look at the constraints nobody saw at first. "
                f"Rather than following slow traditional methods, planners redesigned the workflow from the ground up with strict daily milestones. "
                f"Each stage locked tightly into the next, cutting delays and multiplying speed without sacrificing precision. "
                f"That is why {title[:45]} remains one of the sharpest examples of execution in modern history."
            )
            return {
                "title": title[:55],
                "hook": hook,
                "script": f"{hook} {body}".strip(),
                "tags": ["explainer", "history", "engineering", "documentary", "shorts"],
                "description": f"Visual essay breakdown on {title}. Subscribe to The Spy for more concise deep dives! #Shorts #Explainer",
                "key_used": f"Built-in Procedural Explainer Generator (Hook #{hook_archetype['id'] if hook_archetype else 1})"
            }

        if article.get("source") == "Custom Owner Prompt" or "prompt" in article.get("url", ""):
            hook = f"{hook_archetype['pattern_en']} Here is the truth about {title[:50]}." if hook_archetype else f"Here is the shocking truth about {title[:55]} that everyone is talking about."
            body = (
                f"Security analysts and ethical hackers have revealed critical insights into {title[:50]}. "
                f"Attackers use advanced infiltration techniques to bypass standard security filters, exploit hidden loopholes, "
                f"and gain unauthorized administrative control before anyone notices. "
                f"Understanding these attack vectors is the first step to defending your systems and personal accounts. "
                f"Follow The Spy to stay protected against the latest cyber threats and security exploits."
            )
            full_script = f"{hook} {body}".strip()
            clean_title = f"{title[:45]} Breakdown! 🚨 #Shorts"
            return {
                "title": clean_title,
                "hook": hook,
                "script": full_script,
                "tags": ["cybersecurity", "tech", "shorts", "hacking", "infosec"],
                "description": f"Full security breakdown on {title}. Subscribe to The Spy for daily cyber threat alerts! #Shorts #CyberSecurity",
                "key_used": f"Built-in Procedural Tech Generator (Hook #{hook_archetype['id'] if hook_archetype else 1})"
            }

        if "ai" in category.lower() or "frontier" in category.lower():
            hook = f"{hook_archetype['pattern_en']}" if hook_archetype else "A massive breakthrough in artificial intelligence just shook the entire tech industry."
            body = (
                f"Here is why everyone is talking about {title[:50]}. Researchers have introduced a game-changing "
                f"architecture that dramatically slashes compute costs while outperforming closed-source models across key reasoning benchmarks. "
                f"From deep reasoning tokens to open-weights accessibility, this release completely changes how developers build AI applications. "
                f"The moat around big tech is evaporating. Subscribe to The Spy for daily frontier AI and tech breakdowns."
            )
            full_script = f"{hook} {body}".strip()
            clean_title = f"{title[:45]} Breakdown! 🤖 #Shorts"
            return {
                "title": clean_title,
                "hook": hook,
                "script": full_script,
                "tags": ["artificialintelligence", "ai", "deepseek", "llm", "shorts", "tech"],
                "description": f"Frontier AI analysis on {title}. Subscribe to The Spy! #Shorts #AI #Technology",
                "key_used": f"Built-in Procedural Tech Generator (Hook #{hook_archetype['id'] if hook_archetype else 1})"
            }

        # Extract core subject
        subject = re.sub(r"(?i)\b(vulnerability|critical|exploit|in|flaw|alert|patch|update)\b", "", title).strip()
        subject = re.sub(r"\s+", " ", subject)[:50]

        hook = f"{hook_archetype['pattern_en']}" if hook_archetype else "Security researchers just uncovered a critical exploit exposing millions of systems."
        body = (
            f"Here is how this crazy flaw works. Attackers discovered that by sending a specially crafted "
            f"request, they can completely bypass authentication and seize full root administrative control without needing any password. "
            f"This dangerous loophole actively targets servers running {subject}. Security teams are scrambling to patch "
            f"the vulnerability before automated botnets weaponize it across the internet. "
            f"If you run these systems, apply the official security patch and update your firewall rules immediately before your data is compromised."
        )
        full_script = f"{hook} {body}".strip()

        clean_title = f"Critical Exploit Discovered! 🚨 #Shorts"
        if len(title) < 55:
            clean_title = f"{title} #Shorts"

        return {
            "title": clean_title,
            "hook": hook,
            "script": full_script,
            "tags": ["cybersecurity", "pentesting", "ethicalhacking", "zero_day", "shorts"],
            "description": f"Breaking security analysis on {title}. Stay protected! #Shorts #CyberSecurity #Hacking",
            "key_used": f"Built-in Procedural Tech Generator (Hook #{hook_archetype['id'] if hook_archetype else 1})"
        }

    def generate_with_freellmapi(
        self,
        article: Dict[str, Any],
        hook_archetype: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Calls FreeLLMAPI's OpenAI-compatible /v1/chat/completions endpoint.
        FreeLLMAPI automatically aggregates and rotates across 87 free providers (Groq, Cerebras, Google, Mistral, NVIDIA, DeepSeek).
        """
        import config
        url = f"{config.FREELLMAPI_BASE_URL}/chat/completions"
        cat = article.get("category", "Cybersecurity")
        topic_kind = self._classify_topic(article)
        if topic_kind == "ai":
            active_prompt = VIRAL_PROMPT_AI
        elif topic_kind == "explainer":
            active_prompt = VIRAL_PROMPT_EXPLAINER
        else:
            active_prompt = VIRAL_PROMPT_CYBER

        hook_instruction = ""
        if hook_archetype:
            hook_instruction = f"""

MANDATORY 10-HOOK ROTATION REQUIREMENT (Slot #{hook_archetype['id']} of 10):
Hook Archetype: {hook_archetype['name']}
Required Opening Angle/Hook Pattern: "{hook_archetype['pattern_en']}"
You MUST format your 0-2 second opening hook using this exact formula and tone, tailored specifically to this story."""

        user_content = f"""News Title: {article['title']}
Source: {article.get('source', 'Tech Intelligence')}
Category: {cat}
Details: {article.get('summary', '')}{hook_instruction}

Write the viral short script according to the mandatory rules. Output pure JSON only."""

        headers = {"Content-Type": "application/json"}
        if config.FREELLMAPI_API_KEY:
            headers["Authorization"] = f"Bearer {config.FREELLMAPI_API_KEY}"

        payload = {
            "model": config.FREELLMAPI_MODEL or "auto",
            "messages": [
                {"role": "system", "content": active_prompt},
                {"role": "user", "content": user_content}
            ],
            "temperature": 0.7,
            "response_format": {"type": "json_object"}
        }

        resp = requests.post(url, json=payload, headers=headers, timeout=25)
        if resp.status_code == 200:
            data = resp.json()
            raw_text = data["choices"][0]["message"]["content"]
            raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text.strip(), flags=re.MULTILINE)
            raw_text = re.sub(r"```\s*$", "", raw_text.strip(), flags=re.MULTILINE)
            res = json.loads(raw_text)
            res["key_used"] = f"FreeLLMAPI Gateway ({config.FREELLMAPI_MODEL})"
            return res
        else:
            raise RuntimeError(f"FreeLLMAPI HTTP {resp.status_code}: {resp.text[:120]}")

    def generate_script(self, article: Dict[str, Any], job_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Attempts script generation with:
        1. 10-Hook Viral Rotation Loop (Cycles 1 to 10 perpetually)
        2. FreeLLMAPI Unified Gateway (if enabled and configured)
        3. Automatic key rotation across all configured Gemini API keys
        4. Procedural high-retention tech engine (guarantees zero-failure uptime)
        """
        cat = article.get("category", "Cybersecurity")
        hook_archetype = self.get_hook_archetype(cat, job_id, article=article)
        db.log("INFO", "ScriptWriter", f"Generating script for: '{article['title'][:50]}' (Using Hook #{hook_archetype['id']}: {hook_archetype['name']})")

        # 1. FreeLLMAPI Unified Gateway
        import config
        if config.FREELLMAPI_ENABLED and (config.FREELLMAPI_API_KEY or "localhost" in config.FREELLMAPI_BASE_URL or "127.0.0.1" in config.FREELLMAPI_BASE_URL):
            try:
                db.log("INFO", "ScriptWriter", f"Attempting generation via FreeLLMAPI Gateway ({config.FREELLMAPI_BASE_URL})...")
                result = self.generate_with_freellmapi(article, hook_archetype=hook_archetype)
                db.log("INFO", "ScriptWriter", f"Script successfully generated via FreeLLMAPI (Hook #{hook_archetype['id']})!")
                return result
            except Exception as fe:
                db.log("WARNING", "ScriptWriter", f"FreeLLMAPI gateway failed: {fe}. Falling back to configured API keys...")

        # 2. Configured Gemini API Keys with failover
        if self.keys:
            attempts = 0
            max_attempts = len(self.keys)

            while attempts < max_attempts:
                current_key = self.get_active_key()
                try:
                    result = self.generate_with_gemini_key(article, current_key, hook_archetype=hook_archetype)
                    db.log("INFO", "ScriptWriter", f"Script generated successfully using Key #{self.current_idx + 1} (Hook #{hook_archetype['id']}).")
                    return result
                except Exception as e:
                    err_msg = str(e)
                    db.log("WARNING", "ScriptWriter", f"Key #{self.current_idx + 1} failed: {err_msg[:120]}")
                    self.rotate_to_next_key(reason=err_msg[:60])
                    attempts += 1

            db.log("WARNING", "ScriptWriter", "All configured Gemini keys were exhausted. Switching to procedural engine.")

        # 3. Fallback procedural generation (never fails)
        result = self.generate_procedural_fallback(article, hook_archetype=hook_archetype)
        db.log("INFO", "ScriptWriter", f"Script generated via procedural engine (Hook #{hook_archetype['id']}).")
        return result

    def generate_hindi_hinglish_script(
        self,
        english_script: Dict[str, Any],
        article: Dict[str, Any],
        job_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Adapts the English script into:
        1. 'hindi_speech': Authentic spoken Hindi (Devanagari) for Edge-TTS neural voiceover.
        2. 'hinglish_subtitles': 100% matched Roman/Latin script (Hinglish) for kinetic captions on Instagram.
        Rotates through 10-Hook Viral Loop (Cycles 1 to 10 perpetually) matching the job.
        Guaranteed zero-failure failover.
        """
        cat = article.get("category", "Cybersecurity")
        topic_kind = self._classify_topic(article)
        hook_archetype = self.get_hook_archetype(cat, job_id, article=article)
        db.log(
            "INFO",
            "ScriptWriter",
            f"Generating Hindi Voiceover & Hinglish Subtitles for Instagram Reels (Hook #{hook_archetype['id']}: {hook_archetype['name']})..."
        )
        if article.get("source_type") == "podcast":
            podcast_persons = article.get("podcast_channel") or article.get("source") or "is podcast"
            prompt = f"""You are a top viral Indian creator (like alex.cyberx / The Spy) turning a powerful podcast moment into a high-retention Instagram Reel & YouTube Short.
Your signature voice style is punchy, conversational, and speaks directly to the viewer in modern colloquial Hinglish (e.g. "Suno, ...", "Agar aap sochte ho...", "Lekin asli sach yeh hai:").

Convert this podcast short script into authentic spoken Hindi & kinetic Hinglish subtitles:

Rules:
1. 'hindi_speech': Natural, conversational spoken Hindi written in Devanagari for text-to-speech voiceover.
   - Start directly with a punchy curiosity question or hook matching the podcast topic (do NOT add unrelated hacking/cybersecurity intros unless the podcast is about cybersecurity).
   - Reference {podcast_persons} naturally.
   - Use colloquial creator phrasing: "सुनो", "देखो", "लेकिन सच यह है".
   - CRITICAL NUMBER RULE: ALL numbers, counts, years, percentages, currencies, and multipliers MUST be written in ENGLISH words so the TTS speaks numbers in English.
   - Keep everyday English nouns cleanly (AI, GPU, chip, system, startup, cloud).
   - Conclude cleanly with: "ऐसे ही हाई-वैल्यू पॉडकास्ट ब्रेकडाउन के लिए The Spy को फॉलो करें।"
2. 'hinglish_subtitles': The EXACT SAME spoken sentences written in Roman/Latin script (Hinglish) word-for-word so kinetic captions sync cleanly.

English Script:
{english_script.get('script', '')}

Title: {english_script.get('title', '')}

Output pure JSON only:
{{
  "title": "Viral 50-char Hinglish title with #Reels #Shorts",
  "hook": "Opening Hinglish hook",
  "hindi_speech": "Spoken text in Devanagari Hindi",
  "hinglish_subtitles": "Matching spoken text in Latin Hinglish word-for-word",
  "caption": "Compelling Hinglish caption crediting {podcast_persons} with #Podcast #Shorts #Reels #TheSpy"
}}"""
        else:
            creator_role = (
                "a top viral Indian documentary & visual-essay storyteller (like Vox)"
                if topic_kind == "explainer"
                else "a top viral Indian cybersecurity creator (like alex.cyberx)"
            )
            closing_cta = (
                "Aisi hi gripping stories ke liye The Spy ko follow karein."
                if topic_kind == "explainer"
                else "Cyber threats se safe rehne ke liye The Spy ko follow karein."
            )
            prompt = f"""You are {creator_role} producing high-retention Instagram Reels and YouTube Shorts.
Your signature voice style is punchy, conversational, and speaks directly to the viewer in modern colloquial Hinglish.

Convert this short script into authentic spoken Hindi & kinetic Hinglish subtitles:

MANDATORY ROTATING HOOK (MUST be the opening sentence):
Hindi Hook (Opening): "{hook_archetype['pattern_hi']}"
Hinglish Hook (Opening): "{hook_archetype['pattern_hinglish']}"

Rules:
1. 'hindi_speech': Natural, conversational male creator spoken Hindi written in Devanagari for text-to-speech voiceover.
   - Use masculine Hindi verb/speaker tone naturally where needed ("सोचो ज़रा —", "सुनो —", "लेकिन असली राज़ यह है:").
   - Start directly with the Hindi Hook above or a tight natural adaptation matching the topic.
   - ONE-BREATH CADENCE & PAUSES: Keep each Hindi sentence/clause crisp (8 to 14 words max per breath) and include 1-2 short reaction beats & dramatic pauses using em-dashes ("—") or colons (":") — NEVER write raw ellipses ("...") in spoken text.
   - CRITICAL NUMBER RULE: ALL numbers, counts, years, percentages, currencies, and multipliers MUST be written in ENGLISH words (e.g., "four hundred ten", "one hundred two", "five percent", "fifty million", "six hundred billion", "nineteen thirty", "ten times", "two factor") so the TTS speaks every number in English — NEVER use Hindi number words like "पचास", "लाख", "करोड़", "साढ़े चार", "दस गुना", and NEVER leave raw digits inside Devanagari.
   - Keep familiar English terms crisp and natural (write standalone acronyms cleanly like "AI", "API", "JSON", "FFmpeg").
   - Conclude cleanly with "{closing_cta}"
2. 'hinglish_subtitles': The EXACT SAME spoken sentences, written in Roman/Latin script (Hinglish) word-for-word.
   - Must match the spoken meaning 100% so subtitles sync cleanly.
   - Use English numeric format/words (e.g., "410", "50 million", "5%", "10x") — never Hindi number words like "lakho", "crore", "saadhe chaar", "guna".
   - Start directly with a matching Hinglish Hook.
Example:
hindi_speech: "एक छोटी सी भूल ने fifty million बैंक खातों को लीक कर दिया। हैकर्स ने सिर्फ five percent टाइम में अटैक किया।"
hinglish_subtitles: "Ek choti si bhool ne 50 million bank accounts ko leak kar diya. Hackers ne sirf 5% time mein attack kiya."

English Script:
{english_script.get('script', '')}

Title: {english_script.get('title', '')}

Output pure JSON only:
{{
  "title": "Viral 50-char Hinglish title with #Reels #Shorts",
  "hook": "{hook_archetype['pattern_hinglish'][:50]}",
  "hindi_speech": "Spoken text in Devanagari Hindi starting with the hook",
  "hinglish_subtitles": "Matching spoken text in Latin Hinglish starting with the hook",
  "caption": "Compelling Hinglish Instagram caption with #Shorts #Reels"
}}"""

        # 1. Attempt with FreeLLMAPI if active
        import config
        if config.FREELLMAPI_ENABLED and (config.FREELLMAPI_API_KEY or "localhost" in config.FREELLMAPI_BASE_URL or "127.0.0.1" in config.FREELLMAPI_BASE_URL):
            try:
                url = f"{config.FREELLMAPI_BASE_URL}/chat/completions"
                headers = {"Content-Type": "application/json"}
                if config.FREELLMAPI_API_KEY:
                    headers["Authorization"] = f"Bearer {config.FREELLMAPI_API_KEY}"
                payload = {
                    "model": config.FREELLMAPI_MODEL or "auto",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.7,
                    "response_format": {"type": "json_object"}
                }
                resp = requests.post(url, json=payload, headers=headers, timeout=25)
                if resp.status_code == 200:
                    raw_text = resp.json()["choices"][0]["message"]["content"]
                    raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text.strip(), flags=re.MULTILINE)
                    raw_text = re.sub(r"```\s*$", "", raw_text.strip(), flags=re.MULTILINE)
                    res = json.loads(raw_text)
                    db.log("INFO", "ScriptWriter", f"Hindi/Hinglish script generated with FreeLLMAPI Unified Gateway (Hook #{hook_archetype['id']}).")
                    return res
            except Exception as fe:
                db.log("WARNING", "ScriptWriter", f"FreeLLMAPI Hindi generation failed: {fe}. Falling back to configured keys...")

        if self.keys:
            attempts = 0
            while attempts < len(self.keys):
                api_key = self.get_active_key()
                for model in GEMINI_MODELS:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                    payload = {
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.7, "responseMimeType": "application/json"}
                    }
                    try:
                        resp = requests.post(url, json=payload, timeout=15)
                        if resp.status_code == 200:
                            data = resp.json()
                            raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
                            raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text.strip(), flags=re.MULTILINE)
                            raw_text = re.sub(r"```\s*$", "", raw_text.strip(), flags=re.MULTILINE)
                            res = json.loads(raw_text)
                            db.log("INFO", "ScriptWriter", f"Hindi/Hinglish script generated with Key #{self.current_idx + 1} ({model}, Hook #{hook_archetype['id']})")
                            return res
                    except Exception:
                        pass
                self.rotate_to_next_key(reason="Models exhausted on key")
                attempts += 1

        # Fallback procedural generator for Hindi & Hinglish
        title = article.get("title", "Critical Vulnerability")
        hook_hi = hook_archetype["pattern_hi"]
        hook_hinglish = hook_archetype["pattern_hinglish"]

        if topic_kind == "explainer":
            if "empire state" in title.lower() and "410" in title.lower():
                return {
                    "title": "Empire State Building in 410 Days #Shorts #Reels",
                    "hook": "1930 mein Manhattan mein steel rakhne ki jagah nahi thi",
                    "hindi_speech": (
                        "nineteen thirty में मैनहट्टन की सड़क पर स्टील रखने की जगह तक नहीं थी, फिर भी one hundred two मंजिला एम्पायर स्टेट बिल्डिंग सिर्फ four hundred ten दिनों में खड़ी हो गई। "
                        "सुनो — इसके पीछे कमाल का जस्ट-इन-टाइम लॉजिस्टिक्स था। पेंसिल्वेनिया की मिलों से ट्रेन और ट्रक सीधे क्रेन तक गरम स्टील पहुंचाते थे। "
                        "three thousand four hundred मज़दूरों ने हर हफ्ते four point five मंजिलें तैयार कीं और वक्त से पहले इमारत खोल दी। ऐसी ही कमाल की कहानियों के लिए The Spy को फॉलो करें।"
                    ),
                    "hinglish_subtitles": (
                        "1930 mein Manhattan ki sadak par steel rakhne ki jagah tak nahi thi, phir bhi 102 floor Empire State Building sirf 410 dino mein khadi ho gayi. "
                        "Suno — iske peeche kamaal ka just-in-time logistics tha. Pennsylvania ki mills se train aur truck seedhe crane tak garam steel pahunchate the. "
                        "3,400 workers ne har hafte 4.5 floors taiyar kiye aur waqt se pehle building khol di. Aisi hi kamaal ki stories ke liye The Spy ko follow karein."
                    ),
                    "caption": "How the Empire State Building went up in 410 days! #History #Engineering #Shorts #Reels"
                }
            return {
                "title": f"{title[:42]} #Shorts #Reels",
                "hook": hook_hinglish[:50],
                "hindi_speech": (
                    f"{hook_hi} सुनो — आज हम समझ रहे हैं {title[:45]} के पीछे का असली राज़। "
                    f"लेकिन कमाल की बात यह है: सटीक प्लानिंग और तेज़ लॉजिस्टिक्स ने इस पूरे मिशन को रिकॉर्ड वक्त में मुमकिन बनाया। "
                    f"ऐसी ही शानदार कहानियों के लिए The Spy को फॉलो करें।"
                ),
                "hinglish_subtitles": (
                    f"{hook_hinglish} Suno — aaj hum samajh rahe hain {title[:45]} ke peeche ka asli raaz. "
                    f"Lekin kamaal ki baat yeh hai: sateek planning aur tez logistics ne is poore mission ko record waqt mein mumkin banaya. "
                    f"Aisi hi shaandar stories ke liye The Spy ko follow karein."
                ),
                "caption": f"{title} breakdown! #Explainer #History #Shorts #Reels"
            }

        if article.get("source") == "Custom Owner Prompt" or "prompt" in article.get("url", ""):
            hindi_speech = (
                f"{hook_hi} सुनो — आज हम बात कर रहे हैं {title[:45]} के बारे में। "
                f"सोचो ज़रा, साइबर एक्सपर्ट्स और एथिकल हैकर्स ने इसके खतरनाक अटैक वेक्टर्स का खुलासा किया है। "
                f"लेकिन असली राज़ यह है: अटैकर्स नए लूपहोल्स से डेटा और प्राइवेसी को बड़ा नुकसान पहुंचा सकते हैं। "
                f"साइबर खतरों से सुरक्षित रहने के लिए The Spy को फॉलो करें और सिस्टम्स हमेशा अपडेट रखें।"
            )
            hinglish_subtitles = (
                f"{hook_hinglish} Suno — aaj hum baat kar rahe hain {title[:45]} ke baare mein. "
                f"Socho zara, cyber experts aur ethical hackers ne iske dangerous attack vectors ka khulasa kiya hai. "
                f"Lekin asli raaz yeh hai: attackers naye loopholes se data aur privacy ko bada nuksan pahuncha sakte hain. "
                f"Cyber threats se safe rehne ke liye The Spy ko follow karein aur systems update rakhein."
            )
            return {
                "title": f"🚨 {title[:40]} Breakdown! #Shorts #Reels",
                "hook": hook_hinglish[:50],
                "hindi_speech": hindi_speech,
                "hinglish_subtitles": hinglish_subtitles,
                "caption": f"Full security breakdown on {title}. Stay protected! #CyberSecurity #Hacking #Shorts #Tech #Reels"
            }

        clean_title = re.sub(r"(?i)\b(vulnerability|critical|exploit|in|flaw|alert)\b", "", title).strip()[:40]

        if article.get("source_type") == "podcast":
            podcast_channel = article.get("podcast_channel") or article.get("source") or "is podcast"
            clean_topic = re.sub(r"#\w+|[^\w\s,&\-']", "", title).strip()
            clean_topic = (clean_topic[:48].rsplit(" ", 1)[0] if len(clean_topic) > 48 else clean_topic).strip()
            excerpt_clean = re.sub(r"\s+", " ", (article.get("summary") or english_script.get("script") or title)).strip()[:180]
            hindi_speech = (
                f"सुनो, {podcast_channel} के इस पॉडकास्ट में एक बहुत बड़ा सच सामने आया है। "
                f"अगर आपको लगता है कि {clean_topic} सिर्फ एक आम बात है, तो ध्यान से समझो। "
                f"असली गेम यह है कि ज्यादातर लोग इस गलती की वजह से पीछे रह जाते हैं, जबकि टॉप क्रिएटर्स और लीडर्स सिस्टम को अलग तरह से चलाते हैं। "
                f"ऐसे ही हाई-वैल्यू पॉडकास्ट ब्रेकडाउन के लिए The Spy को फॉलो करें।"
            )
            hinglish_subtitles = (
                f"Suno, {podcast_channel} ke is podcast mein ek bahut bada sach saamne aaya hai. "
                f"Agar aapko lagta hai ki {clean_topic} sirf ek aam baat hai, toh dhyan se samjho. "
                f"Asli game yeh hai ki zyadaatar log is galti ki wajah se peeche reh jaate hain, jabki top leaders system ko alag tarah se chalate hain. "
                f"Aise hi high-value podcast breakdowns ke liye The Spy ko follow karein."
            )
            return {
                "title": f"🎙️ {clean_topic} #Shorts #Reels",
                "hook": f"Suno, {podcast_channel} ke is podcast mein ek bada sach reveal hua.",
                "hindi_speech": hindi_speech,
                "hinglish_subtitles": hinglish_subtitles,
                "caption": f"🎙️ Podcast Breakdown ({podcast_channel}): {excerpt_clean} #Podcast #Shorts #Reels #TheSpy"
            }

        if "ai" in article.get("category", "").lower() or "frontier" in article.get("category", "").lower():
            hindi_speech = (
                f"{hook_hi} सुनो — {clean_title} ने पूरी सिलिकॉन वैली को हिला कर रख दिया है। "
                f"लेकिन असली राज़ यह है: रिसर्चर्स ने ऐसा आर्किटेक्चर तैयार किया है जो पुराने सभी मॉडल्स को पीछे छोड़ रहा है। "
                f"कम लागत और तेज़ एक्यूरेसी के साथ यह टेक्नोलॉजी AI के भविष्य को बदल रही है। "
                f"डेली AI अपडेट्स और टेक ब्रेकडाउन के लिए The Spy को जरूर फॉलो करें।"
            )
            hinglish_subtitles = (
                f"{hook_hinglish} Suno — {clean_title} ne puri Silicon Valley ko hila kar rakh diya hai. "
                f"Lekin asli raaz yeh hai: researchers ne aisa architecture launch kiya hai jo puraane sabhi models ko peeche chhod raha hai. "
                f"Kam cost aur high accuracy ke sath yeh technology AI ke future ko badal rahi hai. "
                f"Daily AI updates aur tech breakdowns ke liye The Spy ko zaroor follow karein."
            )
            return {
                "title": f"🚨 {clean_title} AI Shock! #Shorts #Reels",
                "hook": hook_hinglish[:50],
                "hindi_speech": hindi_speech,
                "hinglish_subtitles": hinglish_subtitles,
                "caption": f"Breaking frontier AI analysis on {clean_title}. Follow The Spy for daily AI and tech insights! #AI #DeepSeek #ChatGPT #Shorts #Tech #Reels"
            }

        hindi_speech = (
            f"{hook_hi} सोचो ज़रा — हमलावर सिर्फ एक क्राफ्टेड रिक्वेस्ट से पूरे सर्वर का एडमिन कंट्रोल ले रहे हैं। "
            f"यह खतरनाक बग सीधे {clean_title} और बड़े प्रोडक्शन सर्वर्स को टारगेट कर रहा है। "
            f"लेकिन असली राज़ यह है: अगर आप यह सिस्टम चलाते हैं, तो तुरंत सिक्योरिटी पैच और फायरवॉल रूल्स अपडेट करें। "
            f"डेली साइबर थ्रेट्स से सुरक्षित रहने के लिए The Spy को फॉलो करें।"
        )
        hinglish_subtitles = (
            f"{hook_hinglish} Socho zara — attackers sirf ek crafted request se pure server ka admin control le rahe hain. "
            f"Yeh dangerous loophole seedhe {clean_title} aur production servers ko target kar raha hai. "
            f"Lekin asli raaz yeh hai: agar aap yeh systems run karte hain, toh turant security patch aur firewall rules update karein. "
            f"Daily cyber threats se safe rehne ke liye The Spy ko follow karein."
        )

        return {
            "title": f"🚨 {clean_title} Alert! #Shorts #Reels",
            "hook": hook_hinglish[:50],
            "hindi_speech": hindi_speech,
            "hinglish_subtitles": hinglish_subtitles,
            "caption": f"Breaking security alert on {clean_title}. Stay safe and update your systems! #CyberSecurity #Hacking #Shorts #Tech #Reels"
        }

    def generate_podcast_short_script(
        self,
        highlight: Dict[str, Any],
        podcast_meta: Dict[str, Any],
        job_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Generates a 35-45s high-retention viral Short script from a YouTube podcast highlight.
        Uses FreeLLMAPI -> Gemini Multi-Key -> Smart Podcast Procedural Fallback.
        """
        import config
        cat = highlight.get("category") or "Podcast Highlight"
        hook_archetype = self.get_hook_archetype(cat, job_id)
        channel = podcast_meta.get("channel") or "YouTube Podcast"
        podcast_title = podcast_meta.get("title") or "Podcast Episode"
        excerpt = (highlight.get("transcript_excerpt") or highlight.get("key_takeaway") or "").strip()
        takeaway = (highlight.get("key_takeaway") or excerpt).strip()
        time_range = f"{highlight.get('start_mmss', '00:00')}-{highlight.get('end_mmss', '00:45')}"

        db.log(
            "INFO",
            "ScriptWriter",
            f"Scripting Podcast Short ({time_range}) from '{channel}' (Hook #{hook_archetype['id']}: {hook_archetype['name']})"
        )

        user_content = (
            f"Podcast Title: {podcast_title}\n"
            f"Host / Channel: {channel}\n"
            f"Clip Window: {time_range}\n"
            f"Highlight Title: {highlight.get('title', '')}\n"
            f"Key Takeaway: {takeaway}\n"
            f"Transcript Excerpt: {excerpt}\n"
            f"Suggested Opening Angle: {highlight.get('hook_en') or hook_archetype['pattern_en']}\n\n"
            f"Write the 85-110 word viral short script in pure JSON."
        )

        # 1. FreeLLMAPI
        if config.FREELLMAPI_ENABLED and (
            config.FREELLMAPI_API_KEY
            or "localhost" in config.FREELLMAPI_BASE_URL
            or "127.0.0.1" in config.FREELLMAPI_BASE_URL
        ):
            try:
                url = f"{config.FREELLMAPI_BASE_URL}/chat/completions"
                headers = {"Content-Type": "application/json"}
                if config.FREELLMAPI_API_KEY:
                    headers["Authorization"] = f"Bearer {config.FREELLMAPI_API_KEY}"
                payload = {
                    "model": config.FREELLMAPI_MODEL or "auto",
                    "messages": [
                        {"role": "system", "content": VIRAL_PROMPT_PODCAST},
                        {"role": "user", "content": user_content}
                    ],
                    "temperature": 0.7,
                    "response_format": {"type": "json_object"}
                }
                resp = requests.post(url, json=payload, headers=headers, timeout=25)
                if resp.status_code == 200:
                    raw_text = resp.json()["choices"][0]["message"]["content"]
                    raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text.strip(), flags=re.MULTILINE)
                    raw_text = re.sub(r"```\s*$", "", raw_text.strip(), flags=re.MULTILINE)
                    res = json.loads(raw_text)
                    res["key_used"] = f"FreeLLMAPI Podcast Engine ({config.FREELLMAPI_MODEL})"
                    return res
            except Exception as fe:
                db.log("WARNING", "ScriptWriter", f"FreeLLMAPI podcast script failed: {fe}")

        # 2. Gemini keys
        if self.keys:
            attempts = 0
            while attempts < len(self.keys):
                api_key = self.get_active_key()
                for model in GEMINI_MODELS:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                    payload = {
                        "contents": [{"parts": [{"text": VIRAL_PROMPT_PODCAST}, {"text": user_content}]}],
                        "generationConfig": {"temperature": 0.7, "responseMimeType": "application/json"}
                    }
                    try:
                        resp = requests.post(url, json=payload, timeout=25)
                        if resp.status_code == 200:
                            raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                            raw_text = re.sub(r"^```(?:json)?\s*", "", raw_text.strip(), flags=re.MULTILINE)
                            raw_text = re.sub(r"```\s*$", "", raw_text.strip(), flags=re.MULTILINE)
                            res = json.loads(raw_text)
                            res["key_used"] = f"Gemini Key #{self.current_idx + 1} ({model})"
                            return res
                    except Exception:
                        pass
                self.rotate_to_next_key(reason="Podcast script generation fallback")
                attempts += 1

        # 3. Procedural podcast fallback
        hook = (highlight.get("hook_en") or hook_archetype["pattern_en"]).strip()
        raw_excerpt = re.sub(r"\s+", " ", excerpt or takeaway or podcast_title).strip()
        short_excerpt = (raw_excerpt[:220].rsplit(" ", 1)[0] if len(raw_excerpt) > 220 else raw_excerpt).rstrip(".,;:")
        body = (
            f"Listen closely to what just came out on {channel}. "
            f"{short_excerpt}. "
            f"Most people overlook this reality, yet it completely changes how you navigate work and growth. "
            f"Save this breakdown and follow The Spy for daily high-signal insights."
        )
        full_script = f"{hook} {body}".strip()
        clean_title = highlight.get("title") or f"{podcast_title[:42]} 🎙️ #Shorts"
        return {
            "title": clean_title,
            "hook": hook,
            "script": full_script,
            "tags": ["podcast", "shorts", "thespy", "ai", "tech"],
            "description": f"🎙️ Key moment ({time_range}) from {podcast_title} by {channel}. #Shorts #Podcast #TheSpy",
            "key_used": f"Procedural Podcast Engine (Hook #{hook_archetype['id']})"
        }

scriptwriter = ScriptWriter()
