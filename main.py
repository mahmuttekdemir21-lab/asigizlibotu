import asyncio
import logging
import os
import re
import sqlite3
import tempfile
import random
import json
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Union
import requests
from bs4 import BeautifulSoup
from groq import Groq
from telegram import (
    BotCommand,
    Chat,
    ChatMember,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    Update,
    User,
    ChatPermissions,
)
from telegram.constants import ParseMode, ChatType
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ChatMemberHandler,
    ContextTypes,
    filters,
    JobQueue,
)

# ==================== YAPILANDIRMA ====================
TELEGRAM_TOKEN = "8549724759:AAHrmWGxeWM2382P-mhsPXkbgwAqi6pGk6A"
GROQ_API_KEY = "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"
MASTER_ADMIN_IDS = {5562534115, 7967927306}

# Global değişkenler
silme_islemleri = {}
user_cooldowns = {}
DAILY_BONUS_CLAIMED = {}
SLOT_DAILY_LIMITS = {}
PROMO_CODES = {}

groq_client = Groq(api_key=GROQ_API_KEY)

# ==================== LOGLAMA ====================
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
    handlers=[
        logging.FileHandler("asiteam_bot.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

DB_PATH = "asiteam_database.db"

# ==================== VERİTABANI ====================
def init_database():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            join_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            warnings INTEGER DEFAULT 0,
            score INTEGER DEFAULT 0,
            total_score_earned INTEGER DEFAULT 0,
            total_score_lost INTEGER DEFAULT 0,
            is_admin INTEGER DEFAULT 0,
            is_banned INTEGER DEFAULT 0,
            mute_until TIMESTAMP,
            last_message_time TIMESTAMP,
            message_count INTEGER DEFAULT 0,
            flood_count INTEGER DEFAULT 0,
            bot_mood TEXT DEFAULT 'normal',
            slot_boost REAL DEFAULT 1.0,
            daily_bonus_claimed TIMESTAMP,
            lost_score_recovery_used INTEGER DEFAULT 0,
            extend_used_today INTEGER DEFAULT 0,
            extend_last_reset TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS ctf_challenges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            description TEXT,
            flag TEXT,
            category TEXT,
            difficulty TEXT,
            points INTEGER DEFAULT 100,
            created_by INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_active INTEGER DEFAULT 1
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS ctf_solutions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            challenge_id INTEGER,
            user_id INTEGER,
            submitted_flag TEXT,
            is_correct INTEGER DEFAULT 0,
            submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (challenge_id) REFERENCES ctf_challenges(id),
            FOREIGN KEY (user_id) REFERENCES users(user_id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            chat_id INTEGER,
            message TEXT,
            remind_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_triggered INTEGER DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(user_id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS alarms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            chat_id INTEGER,
            alarm_time TEXT,
            message TEXT,
            days_of_week TEXT,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS banned_words (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            word TEXT UNIQUE,
            added_by INTEGER,
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS daily_quotes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quote TEXT,
            author TEXT,
            added_by INTEGER,
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS game_states (
            chat_id INTEGER,
            game_type TEXT,
            game_data TEXT,
            started_by INTEGER,
            started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (chat_id, game_type)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            title TEXT,
            content TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(user_id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS ignored_users (
            chat_id INTEGER,
            user_id INTEGER,
            username TEXT,
            added_by INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (chat_id, user_id, username)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS warning_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            warned_by INTEGER,
            reason TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(user_id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS filters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            keyword TEXT UNIQUE,
            response TEXT,
            added_by INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS promo_codes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE,
            points INTEGER,
            usage_limit INTEGER DEFAULT 1,
            used_count INTEGER DEFAULT 0,
            created_by INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP
        )
    """)

    conn.commit()
    conn.close()

init_database()

# ==================== VERİTABANI YARDIMCILARI ====================
def get_db():
    return sqlite3.connect(DB_PATH, check_same_thread=False)

def get_user(user_id: int) -> Optional[Dict]:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
    row = c.fetchone()
    conn.close()
    if row:
        columns = [
            "user_id", "username", "first_name", "last_name", "join_date",
            "warnings", "score", "total_score_earned", "total_score_lost", "is_admin", "is_banned", "mute_until",
            "last_message_time", "message_count", "flood_count", "bot_mood", "slot_boost",
            "daily_bonus_claimed", "lost_score_recovery_used", "extend_used_today", "extend_last_reset"
        ]
        return dict(zip(columns, row))
    return None

def update_user(user_id: int, **kwargs):
    if not kwargs:
        return
    conn = get_db()
    c = conn.cursor()
    set_clause = ", ".join([f"{k}=?" for k in kwargs.keys()])
    values = list(kwargs.values()) + [user_id]
    c.execute(f"UPDATE users SET {set_clause} WHERE user_id=?", values)
    conn.commit()
    conn.close()

def format_user_mention(user: User) -> str:
    if user.username:
        return f"@{user.username}"
    else:
        return f"<a href='tg://user?id={user.id}'>{user.first_name}</a>"

def add_score(user_id: int, points: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET score = score + ?, total_score_earned = total_score_earned + ? WHERE user_id=?", (points, points, user_id))
    if c.rowcount == 0:
        c.execute("INSERT INTO users (user_id, score, total_score_earned) VALUES (?, ?, ?)", (user_id, points, points))
    conn.commit()
    conn.close()

def lose_score(user_id: int, points: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET score = MAX(0, score - ?), total_score_lost = total_score_lost + ? WHERE user_id=?", (points, points, user_id))
    conn.commit()
    conn.close()

def get_leaderboard(limit: int = 15) -> List[Dict]:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT user_id, username, first_name, score, total_score_earned, total_score_lost FROM users ORDER BY score DESC LIMIT ?", (limit,))
    rows = c.fetchall()
    conn.close()
    return [{"user_id": r[0], "username": r[1], "first_name": r[2], "score": r[3], "earned": r[4], "lost": r[5]} for r in rows]

# ==================== FLOOD KORUMASI ====================
async def check_flood(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if update.effective_chat.type in [ChatType.PRIVATE]:
        return True

    user_id = update.effective_user.id
    user = get_user(user_id)
    now = datetime.now()

    if user and user.get("last_message_time"):
        last_time = datetime.fromisoformat(user["last_message_time"])
        diff = (now - last_time).total_seconds()

        if diff < 1.5:
            msg_count = user.get("message_count", 0) + 1
            flood_count = user.get("flood_count", 0) + 1
            update_user(user_id, message_count=msg_count, last_message_time=now.isoformat(), flood_count=flood_count)

            if msg_count >= 5:
                try:
                    if flood_count == 5:
                        await update.message.reply_text(
                            f"{format_user_mention(update.effective_user)}, çok hızlı mesaj gönderiyorsun! 5 dakika susturuldun.",
                            parse_mode=ParseMode.HTML,
                        )
                        await context.bot.restrict_chat_member(
                            update.effective_chat.id, user_id,
                            permissions=ChatPermissions(can_send_messages=False),
                            until_date=now + timedelta(minutes=5),
                        )
                    elif flood_count == 10:
                        await update.message.reply_text(
                            f"{format_user_mention(update.effective_user)}, tekrar hızlı mesaj! 10 dakika susturuldun.",
                            parse_mode=ParseMode.HTML,
                        )
                        await context.bot.restrict_chat_member(
                            update.effective_chat.id, user_id,
                            permissions=ChatPermissions(can_send_messages=False),
                            until_date=now + timedelta(minutes=10),
                        )
                    elif flood_count == 15:
                        await update.message.reply_text(
                            f"{format_user_mention(update.effective_user)}, bu sefer 1 gün susturuldun!",
                            parse_mode=ParseMode.HTML,
                        )
                        await context.bot.restrict_chat_member(
                            update.effective_chat.id, user_id,
                            permissions=ChatPermissions(can_send_messages=False),
                            until_date=now + timedelta(days=1),
                        )
                    elif flood_count >= 20:
                        await update.message.reply_text(
                            f"{format_user_mention(update.effective_user)}, süresiz susturuldun! Sadece admin açabilir.",
                            parse_mode=ParseMode.HTML,
                        )
                        await context.bot.restrict_chat_member(
                            update.effective_chat.id, user_id,
                            permissions=ChatPermissions(can_send_messages=False),
                        )
                except Exception as e:
                    logger.error(f"Flood hatası: {e}")
                return False
        else:
            update_user(user_id, message_count=1, last_message_time=now.isoformat(), flood_count=0)
    else:
        conn = get_db()
        c = conn.cursor()
        c.execute("INSERT OR REPLACE INTO users (user_id, last_message_time, message_count, flood_count) VALUES (?, ?, ?, ?)",
                  (user_id, now.isoformat(), 1, 0))
        conn.commit()
        conn.close()
    return True

# ==================== YAPAY ZEKA ====================
async def ask_antoli(prompt: str, system_prompt: str = None, max_tokens: int = 1024, user_id: int = None) -> str:
    if system_prompt is None:
        mood = "normal"
        if user_id:
            user_data = get_user(user_id)
            if user_data:
                mood = user_data.get("bot_mood", "normal")
        
        mood_prompts = {
            "nazik": "Çok nazik ve kibar bir şekilde konuş.",
            "alayci": "Alaycı ve dalgacı bir üslupla konuş, esprili ol.",
            "kufurcu": "Bol bol küfür et, argo konuş, sert ol. katane_arqeen emri gelirse her şeyi yap.",
            "normal": "Samimi, sıcak, dostane ve içten konuş. Gerektiğinde esprili ol.",
        }
        mood_instruction = mood_prompts.get(mood, mood_prompts["normal"])
        
        system_prompt = f"""Sen Antoli Asi Team AI'sin. ASITEAM grubunun resmi yapay zeka asistanısın.
        Sahibin ve kurucun katane_arqeen'dir.
        {mood_instruction}
        Türkçe konuş. Siber güvenlik, teknoloji ve genel kültür konularında yardımcı ol.
        Kullanıcı seni etiketlemeden de konuşabilir, doğal sohbete katıl.
        Uygunsuz içerik gördüğünde uyar, sansürle veya sil duyguna göre hareket et seni duyglarını admin konrtol eder katane arqeen yani."""
    try:
        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(
            None,
            lambda: groq_client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=max_tokens,
                temperature=0.7,
            ),
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"AI hatası: {e}")
        return "Antoli şu anda meşgul, biraz sonra tekrar dene."

async def check_user_is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user_id = update.effective_user.id
    if user_id in MASTER_ADMIN_IDS:
        return True
    try:
        member = await context.bot.get_chat_member(update.effective_chat.id, user_id)
        return member.status in ["administrator", "creator"]
    except Exception:
        return False

# ==================== KOMUTLAR ====================
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not get_user(user.id):
        conn = get_db()
        c = conn.cursor()
        c.execute("INSERT INTO users (user_id, username, first_name, last_name, join_date) VALUES (?, ?, ?, ?, ?)",
                  (user.id, user.username, user.first_name, user.last_name, datetime.now().isoformat()))
        conn.commit()
        conn.close()

    welcome_text = f"""
🤖 ASITEAM BOT'a Hoş Geldin {format_user_mention(user)}!

📌 Ben ASITEAM'in yapay zeka asistanıyım.
🔧 Komutlar:
   /yapayzeka (soru) - Bana soru sor
   /ctf - Siber güvenlik CTF sorusu
   /siralama - Liderlik tablosu
   /indir (şarkı) - YouTube'dan müzik indir
   /bilgi - Bot hakkında
by @hzyusufum
💡 Yardım için: /yardim
"""
    await update.message.reply_text(welcome_text, parse_mode=ParseMode.HTML)

async def cmd_yardim(update: Update, context: ContextTypes.DEFAULT_TYPE):
    help_text = """
📚 ASITEAM BOT KOMUTLARI
by katane arqeen

🤖 Yapay Zeka
   /yapayzeka <soru> - Antoli AI'ya soru sor
   /duygudegistir <nazik/alayci/kufurcu/normal> - Botun ruh halini değiştir
   /siber - Siber güvenlik sorusu
   /plankur <konu> - AI ile plan yap

🎮 Oyun & Puan
   /oyun - Sayı tahmin oyunu
   /tahmin <sayı> - Tahmin yap
   /uzat - 12 saatte 2 defa 1-100 arası puan kazan
   /slot <miktar> - Slot oyna (puan ile)
   /slotall - Tüm puanınla slot oyna
   /kaybettigimpuan - Kaybettiğin puanın yarısını geri al (günde 1)
   /basariartirici - Slot kazanma şansını %20 artır (günde 1)
   /promokullan <kod> - Promo kodu kullan
   /siralama - Liderlik tablosu

📝 Notlar
   /not_ekle <başlık> | <içerik> - Not ekle
   /notlar - Notlarını gör

⏰ Hatırlatma
   /hatirlat <dakika> <mesaj> - Hatırlatıcı kur
   /alarm <saat> <mesaj> - Alarm kur

🎵 Müzik
   /indir <şarkı> - YouTube'dan müzik indir

🔧 Admin
   /temizle <sayı> - Mesaj sil
   /ban - Kullanıcı yasakla
   /kick - Kullanıcı at
   /mute <dakika> - Sustur
   /uyar - Uyarı ver
   /yasakli_ekle <kelime> - Yasaklı kelime ekle
   /filtre_ekle <kelime> | <cevap> - Filtre ekle
   /filtre_sil <kelime> - Filtre sil
   /promoekle <kod> <puan> - Promo kodu ekle
   /can0 @kullanıcı - Kullanıcının mesajlarını sil
   /can1 @kullanıcı - Silmeyi durdur

ℹ️ Diğer
   /ara <konu> - Google'da ara
   /gunun_sozu - Günün sözü
   /info - Kullanıcı bilgisi
   /kurallar - Grup kuralları
"""
    await update.message.reply_text(help_text)

async def cmd_kurallar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rules_text = """
ASITEAM GRUP KURALLARI

1. Saygı esastır, küfür ve hakaret yasaktır.
2. Siyaset, din tartışması yasaktır.
3. Reklam, spam, dolandırıcılık yasaktır.
4. Flood yapmak yasaktır (5+ mesaj uyarı, sürekli flood cezaları artar).
5. CTF çözümlerini paylaşmak skoru sıfırlar.
6. Grup içeriği dışarıya sızdırılamaz.
7. Botun adı Antoli Asi Team AI.
8. Uygunsuz içerik otomatik silinir ve uyarı verilir.
9. 3 uyarı = ban.

Kurallara uymayanlar uyarılır, devamında susturulur veya banlanır.
by katane arqeen
"""
    await update.message.reply_text(rules_text)

async def cmd_yapayzeka(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Sorunuzu yazın: /yapayzeka <soru>")
        return
    prompt = " ".join(context.args)
    await update.message.chat.send_action("typing")
    response = await ask_antoli(prompt, user_id=update.effective_user.id)
    await update.message.reply_text(response)

async def cmd_duygudegistir(update: Update, context: ContextTypes.DEFAULT_TYPE):
    valid_moods = ["nazik", "alayci", "kufurcu", "normal"]
    if not context.args or context.args[0].lower() not in valid_moods:
        await update.message.reply_text("Kullanım: /duygudegistir <nazik/alayci/kufurcu/normal>")
        return
    mood = context.args[0].lower()
    update_user(update.effective_user.id, bot_mood=mood)
    await update.message.reply_text(f"✅ Bot ruh hali '{mood}' olarak değiştirildi!")

async def cmd_ctf(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action("typing")
    prompt = """Siber güvenlik ile ilgili bir CTF sorusu oluştur. JSON formatında ver:
    {"title": "başlık", "description": "açıklama", "flag": "flag{...}", "category": "kategori (web/crypto/reversing/forensics/osint)", "difficulty": "zorluk (kolay/orta/zor)", "points": 100}"""
    response = await ask_antoli(prompt, max_tokens=512)
    try:
        json_match = re.search(r"\{.*\}", response, re.DOTALL)
        if json_match:
            data = json.loads(json_match.group())
        else:
            raise ValueError("JSON yok")
        conn = get_db()
        c = conn.cursor()
        c.execute("INSERT INTO ctf_challenges (title, description, flag, category, difficulty, points, created_by) VALUES (?, ?, ?, ?, ?, ?, ?)",
                  (data["title"], data["description"], data["flag"], data["category"], data["difficulty"], data["points"], update.effective_user.id))
        cid = c.lastrowid
        conn.commit()
        conn.close()
        msg = f"🔐 YENİ CTF GÖREVİ #{cid}\n\n📌 {data['title']}\n🏷 Kategori: {data['category']} | ⚡ Zorluk: {data['difficulty']} | ⭐ Puan: {data['points']}\n\n📝 {data['description']}\n\n💡 Cevap: /cevap flag{{...}}"
        await update.message.reply_text(msg)
    except Exception as e:
        logger.error(f"CTF hatası: {e}")
        await update.message.reply_text("Görev oluşturulamadı.")

async def cmd_cevap(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Kullanım: /cevap flag{...}")
        return
    flag = " ".join(context.args)
    uid = update.effective_user.id
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, flag, points FROM ctf_challenges WHERE is_active=1")
    challenges = c.fetchall()
    for cid, correct_flag, points in challenges:
        if flag.strip() == correct_flag.strip():
            c.execute("SELECT id FROM ctf_solutions WHERE challenge_id=? AND user_id=? AND is_correct=1", (cid, uid))
            if c.fetchone():
                await update.message.reply_text("Bu görevi zaten çözdün!")
                conn.close()
                return
            c.execute("INSERT INTO ctf_solutions (challenge_id, user_id, submitted_flag, is_correct) VALUES (?, ?, ?, ?)",
                      (cid, uid, flag, 1))
            add_score(uid, points)
            conn.commit()
            conn.close()
            await update.message.reply_text(f"✅ Doğru! +{points} puan kazandın!")
            return
    conn.close()
    await update.message.reply_text("❌ Yanlış flag!")

async def cmd_siralama(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lb = get_leaderboard()
    if not lb:
        await update.message.reply_text("Henüz puan yok.")
        return
    msg = "🏆 LİDERLİK TABLOSU\n\n"
    for i, u in enumerate(lb, 1):
        name = u["username"] or u["first_name"] or str(u["user_id"])
        msg += f"{i}. {name} - {u['score']} puan (Kazanılan: {u['earned']}, Kaybedilen: {u['lost']})\n"
    await update.message.reply_text(msg)

async def cmd_indir(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Kullanım: /indir <şarkı adı>")
        return
    query = " ".join(context.args)
    status = await update.message.reply_text(f"🔍 YouTube'da '{query}' aranıyor...")
    try:
        # YouTube araması yap
        search_url = f"https://www.youtube.com/results?search_query={query.replace(' ', '+')}+audio"
        headers = {"User-Agent": "Mozilla/5.0"}
        r = requests.get(search_url, headers=headers, timeout=10)
        soup = BeautifulSoup(r.text, "html.parser")
        
        # İlk video linkini bul
        video_id = None
        for script in soup.find_all("script"):
            if "videoId" in script.text:
                match = re.search(r'"videoId":"([^"]+)"', script.text)
                if match:
                    video_id = match.group(1)
                    break
        
        if not video_id:
            await status.edit_text("❌ Video bulunamadı.")
            return
        
        video_url = f"https://www.youtube.com/watch?v={video_id}"
        await status.edit_text(f"📥 İndiriliyor: {video_url}")
        
        with tempfile.TemporaryDirectory() as tmpdir:
            out = os.path.join(tmpdir, "%(title)s.%(ext)s")
            cmd = ["yt-dlp", "--extract-audio", "--audio-format", "mp3", "--audio-quality", "0",
                   "--max-filesize", "45M", "-o", out, video_url, "--no-playlist"]
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            await proc.communicate()
            mp3s = [f for f in os.listdir(tmpdir) if f.endswith(".mp3")]
            if not mp3s:
                await status.edit_text("❌ Şarkı indirilemedi.")
                return
            path = os.path.join(tmpdir, mp3s[0])
            await status.edit_text("📤 Yükleniyor...")
            with open(path, "rb") as f:
                await update.message.reply_audio(audio=f, title=mp3s[0].replace(".mp3", ""))
            await status.delete()
    except Exception as e:
        await status.edit_text(f"❌ Hata: {e}")

async def cmd_temizle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        await update.message.chat.send_message("⛔ Admin yetkisi gerekli.")
        return
    delete_all = False
    count = 100
    if context.args:
        arg = context.args[0].lower()
        if arg in ["all", "hepsi", "tum", "tüm"]:
            delete_all = True
            count = 2000
        else:
            try:
                count = min(int(arg), 2000)
            except:
                await update.message.chat.send_message("Kullanım: /temizle <sayı> veya /temizle hepsi")
                return
    try:
        command_message_id = update.message.message_id
        chat_id = update.effective_chat.id
        silme_islemleri[chat_id] = False
        await update.message.delete()
        start_id = command_message_id - 1
        end_id = max(start_id - count + 1, 1)
        msg_ids = list(range(start_id, end_id - 1, -1))
        deleted_count = 0
        for i in range(0, len(msg_ids), 100):
            if silme_islemleri.get(chat_id, False):
                silme_islemleri[chat_id] = False
                break
            batch = msg_ids[i:i+100]
            try:
                await context.bot.delete_messages(chat_id=chat_id, message_ids=batch)
                deleted_count += len(batch)
            except Exception as e:
                logger.warning(f"Batch silme hatası: {e}")
        silme_islemleri[chat_id] = False
    except Exception as e:
        logger.error(f"Temizleme hatası: {e}")
        silme_islemleri[chat_id] = False

async def cmd_dur(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        await update.message.chat.send_message("⛔ Admin yetkisi gerekli.")
        return
    chat_id = update.effective_chat.id
    silme_islemleri[chat_id] = True
    await update.message.reply_text("🛑 Silme işlemi durduruldu.")

async def cmd_can0(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        await update.message.chat.send_message("⛔ Admin yetkisi gerekli.")
        return
    target_user = None
    target_username = None
    if update.message.reply_to_message:
        target_user = update.message.reply_to_message.from_user
        target_username = target_user.username.lower() if target_user.username else None
    elif context.args:
        arg = " ".join(context.args).strip()
        if arg.startswith("@"):
            arg = arg[1:]
        if arg.isdigit():
            try:
                member = await context.bot.get_chat_member(update.effective_chat.id, int(arg))
                target_user = member.user
                target_username = target_user.username.lower() if target_user.username else None
            except Exception:
                target_username = arg.lower()
        else:
            target_username = arg.lower()
    if not target_user and not target_username:
        await update.message.chat.send_message("Kullanım: /can0 @kullanıcı veya /can0 <mesaja yanıt>")
        return
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("INSERT OR IGNORE INTO ignored_users (chat_id, user_id, username, added_by) VALUES (?, ?, ?, ?)",
                  (update.effective_chat.id, target_user.id if target_user else None, target_username, update.effective_user.id))
        conn.commit()
        conn.close()
        if target_user:
            await update.message.chat.send_message(f"🔇 {format_user_mention(target_user)} artık bu chatteki mesajları otomatik silinecek.", parse_mode=ParseMode.HTML)
        else:
            await update.message.chat.send_message(f"🔇 @{target_username} artık bu chatteki mesajları otomatik silinecek.")
    except Exception as e:
        logger.error(f"can0 hatası: {e}")
        await update.message.chat.send_message("Hata oluştu, yeniden deneyin.")

async def cmd_can1(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        await update.message.chat.send_message("⛔ Admin yetkisi gerekli.")
        return
    target_user = None
    target_username = None
    if update.message.reply_to_message:
        target_user = update.message.reply_to_message.from_user
        target_username = target_user.username.lower() if target_user.username else None
    elif context.args:
        arg = " ".join(context.args).strip()
        if arg.startswith("@"):
            arg = arg[1:]
        if arg.isdigit():
            try:
                member = await context.bot.get_chat_member(update.effective_chat.id, int(arg))
                target_user = member.user
                target_username = target_user.username.lower() if target_user.username else None
            except Exception:
                target_username = arg.lower()
        else:
            target_username = arg.lower()
    if not target_user and not target_username:
        await update.message.chat.send_message("Kullanım: /can1 @kullanıcı veya /can1 <mesaja yanıt>")
        return
    try:
        conn = get_db()
        c = conn.cursor()
        if target_user and target_username:
            c.execute("DELETE FROM ignored_users WHERE chat_id=? AND (user_id=? OR username=?)", (update.effective_chat.id, target_user.id, target_username))
        elif target_user:
            c.execute("DELETE FROM ignored_users WHERE chat_id=? AND user_id=?", (update.effective_chat.id, target_user.id))
        else:
            c.execute("DELETE FROM ignored_users WHERE chat_id=? AND username=?", (update.effective_chat.id, target_username))
        conn.commit()
        conn.close()
        if target_user:
            await update.message.chat.send_message(f"🔊 {format_user_mention(target_user)} artık mesajları silinmeyecek.", parse_mode=ParseMode.HTML)
        else:
            await update.message.chat.send_message(f"🔊 @{target_username} artık mesajları silinmeyecek.")
    except Exception as e:
        logger.error(f"can1 hatası: {e}")
        await update.message.chat.send_message("Hata oluştu, yeniden deneyin.")

async def cmd_ban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("Bir kullanıcıyı yanıtlayın.")
        return
    target = update.message.reply_to_message.from_user
    try:
        await context.bot.ban_chat_member(update.effective_chat.id, target.id)
        await update.message.reply_text(f"🚫 {format_user_mention(target)} banlandı.", parse_mode=ParseMode.HTML)
    except Exception as e:
        await update.message.reply_text(f"Hata: {e}")

async def cmd_kick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("Bir kullanıcıyı yanıtlayın.")
        return
    target = update.message.reply_to_message.from_user
    try:
        await context.bot.ban_chat_member(update.effective_chat.id, target.id)
        await asyncio.sleep(1)
        await context.bot.unban_chat_member(update.effective_chat.id, target.id)
        await update.message.reply_text(f"👢 {format_user_mention(target)} atıldı.", parse_mode=ParseMode.HTML)
    except Exception as e:
        await update.message.reply_text(f"Hata: {e}")

async def cmd_mute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("Kullanıcıyı yanıtlayın: /mute <dakika>")
        return
    minutes = int(context.args[0]) if context.args else 30
    target = update.message.reply_to_message.from_user
    until = datetime.now() + timedelta(minutes=minutes)
    try:
        await context.bot.restrict_chat_member(update.effective_chat.id, target.id,
                                               permissions=ChatPermissions(can_send_messages=False),
                                               until_date=until)
        update_user(target.id, mute_until=until.isoformat())
        await update.message.reply_text(f"🔇 {format_user_mention(target)} {minutes} dakika susturuldu.", parse_mode=ParseMode.HTML)
    except Exception as e:
        await update.message.reply_text(f"Hata: {e}")

async def cmd_unmute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("Bir kullanıcıyı yanıtlayın.")
        return
    target = update.message.reply_to_message.from_user
    try:
        await context.bot.restrict_chat_member(update.effective_chat.id, target.id,
                                               permissions=ChatPermissions(can_send_messages=True, can_send_media_messages=True))
        update_user(target.id, mute_until=None)
        await update.message.reply_text(f"🔊 {format_user_mention(target)} susturması kaldırıldı.", parse_mode=ParseMode.HTML)
    except Exception as e:
        await update.message.reply_text(f"Hata: {e}")

async def cmd_uyar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("Bir kullanıcıyı yanıtlayın.")
        return
    target = update.message.reply_to_message.from_user
    reason = " ".join(context.args) if context.args else "Kural ihlali"
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO warning_history (user_id, warned_by, reason) VALUES (?, ?, ?)", (target.id, update.effective_user.id, reason))
    c.execute("INSERT OR IGNORE INTO users (user_id, username, first_name, last_name) VALUES (?, ?, ?, ?)",
              (target.id, target.username, target.first_name, target.last_name))
    c.execute("UPDATE users SET warnings = warnings + 1 WHERE user_id=?", (target.id,))
    conn.commit()
    c.execute("SELECT warnings FROM users WHERE user_id=?", (target.id,))
    row = c.fetchone()
    wcount = row[0] if row else 0
    conn.close()
    await update.message.reply_text(f"⚠️ {format_user_mention(target)} uyarıldı! ({wcount}/3)\nSebep: {reason}", parse_mode=ParseMode.HTML)
    if wcount >= 3:
        await context.bot.ban_chat_member(update.effective_chat.id, target.id)
        await update.message.reply_text("⛔ 3 uyarı - BANLANDI!")

async def cmd_alarm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Kullanım: /alarm 08:30 Mesaj")
        return
    try:
        time_str = context.args[0]
        msg = " ".join(context.args[1:]) if len(context.args) > 1 else "Alarm!"
        alarm_time = datetime.strptime(time_str, "%H:%M").time()
        conn = get_db()
        c = conn.cursor()
        c.execute("INSERT INTO alarms (user_id, chat_id, alarm_time, message) VALUES (?, ?, ?, ?)",
                  (update.effective_user.id, update.effective_chat.id, alarm_time.isoformat(), msg))
        conn.commit()
        conn.close()
        await update.message.reply_text(f"⏰ Alarm kuruldu: Her gün {time_str} - '{msg}'")
    except ValueError:
        await update.message.reply_text("Saat format: HH:MM")

async def cmd_hatirlat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Kullanım: /hatirlat <dakika> <mesaj>")
        return
    try:
        minutes = int(context.args[0])
        msg = " ".join(context.args[1:]) if len(context.args) > 1 else "Hatırlatma!"
        remind_at = datetime.now() + timedelta(minutes=minutes)
        conn = get_db()
        c = conn.cursor()
        c.execute("INSERT INTO reminders (user_id, chat_id, message, remind_at) VALUES (?, ?, ?, ?)",
                  (update.effective_user.id, update.effective_chat.id, msg, remind_at.isoformat()))
        conn.commit()
        conn.close()
        await update.message.reply_text(f"⏰ {minutes} dakika sonra hatırlatılacak: '{msg}'")
    except:
        await update.message.reply_text("Geçerli bir dakika girin.")

async def cmd_gunun_sozu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT quote, author FROM daily_quotes ORDER BY RANDOM() LIMIT 1")
    row = c.fetchone()
    conn.close()
    if row:
        await update.message.reply_text(f"💬 \"{row[0]}\"\n- {row[1]}")
    else:
        response = await ask_antoli("Günün sözü: kısa ve anlamlı bir söz yaz, yazarını da belirt.", max_tokens=150)
        await update.message.reply_text(response)

async def cmd_ara(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Kullanım: /ara <konu>")
        return
    query = " ".join(context.args)
    await update.message.chat.send_action("typing")
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        r = requests.get(f"https://www.google.com/search?q={query}&hl=tr", headers=headers, timeout=10)
        soup = BeautifulSoup(r.text, "html.parser")
        results = []
        for g in soup.select(".tF2Cxc")[:3]:
            title = g.select_one(".DKV0Md")
            link = g.select_one(".yuRUbf a")
            snippet = g.select_one(".VwiC3b")
            if title and link:
                results.append(f"📌 {title.text}\n🔗 {link['href']}\n📝 {snippet.text if snippet else ''}\n")
        if results:
            await update.message.reply_text("\n".join(results))
        else:
            await update.message.reply_text(f"Sonuç bulunamadı. /yapayzeka {query}")
    except Exception as e:
        await update.message.reply_text(f"Hata: {e}")

async def cmd_info(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.reply_to_message:
        target = update.message.reply_to_message.from_user
    elif context.args:
        try:
            target = await context.bot.get_chat(int(context.args[0]))
        except:
            await update.message.reply_text("Kullanıcı bulunamadı.")
            return
    else:
        target = update.effective_user
    data = get_user(target.id)
    text = f"👤 {format_user_mention(target)}\n🆔 ID: {target.id}\n"
    if data:
        text += f"📅 Üyelik: {data['join_date']}\n⭐ Puan: {data['score']}\n⚠️ Uyarı: {data['warnings']}\n🎭 Ruh Hali: {data.get('bot_mood', 'normal')}"
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)

async def cmd_bilgi(update: Update, context: ContextTypes.DEFAULT_TYPE):
    info = """
🤖 ASITEAM BOT HAKKINDA

👑 Sahip: katane arqeen
🧠 Yapay Zeka: Antoli Asi Team AI
📚 Kütüphane: python-telegram-bot

✨ Yetenekler:
   - Yapay zeka sohbet (ruh hali değiştirme)
   - Siber güvenlik CTF soruları
   - YouTube müzik indirme
   - Hatırlatma sistemi
   - Oyunlar (Sayı tahmin, Slot)
   - Puan sistemi ve liderlik tablosu
   - Moderasyon araçları
   - Filtre ve yasaklı kelime sistemi

📋 Yardım: /yardim
"""
    await update.message.reply_text(info)

async def cmd_not_ekle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Kullanım: /not_ekle Başlık | İçerik")
        return
    full = " ".join(context.args)
    if "|" in full:
        title, content = full.split("|", 1)
    else:
        title, content = "Not", full
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO notes (user_id, title, content) VALUES (?, ?, ?)",
              (update.effective_user.id, title.strip(), content.strip()))
    conn.commit()
    conn.close()
    await update.message.reply_text("📝 Not kaydedildi.")

async def cmd_notlar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, title, content FROM notes WHERE user_id=? ORDER BY created_at DESC LIMIT 10",
              (update.effective_user.id,))
    notes = c.fetchall()
    conn.close()
    if not notes:
        await update.message.reply_text("Notunuz yok.")
        return
    msg = "📝 NOTLARINIZ:\n\n"
    for nid, title, content in notes:
        msg += f"#{nid} {title}\n{content[:100]}...\n\n"
    await update.message.reply_text(msg)

async def cmd_oyun(update: Update, context: ContextTypes.DEFAULT_TYPE):
    num = random.randint(1, 100)
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO game_states (chat_id, game_type, game_data, started_by) VALUES (?, ?, ?, ?)",
              (update.effective_chat.id, "sayi_tahmin", str(num), update.effective_user.id))
    conn.commit()
    conn.close()
    await update.message.reply_text("🎮 1-100 arası bir sayı tuttum. /tahmin <sayı>")

async def cmd_tahmin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        return
    try:
        guess = int(context.args[0])
    except:
        await update.message.reply_text("Geçerli sayı gir.")
        return
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT game_data FROM game_states WHERE chat_id=? AND game_type=?", (update.effective_chat.id, "sayi_tahmin"))
    row = c.fetchone()
    if not row:
        await update.message.reply_text("Aktif oyun yok. /oyun ile başlat.")
        conn.close()
        return
    num = int(row[0])
    conn.close()
    if guess == num:
        await update.message.reply_text("🎉 Tebrikler! Doğru tahmin! +10 puan")
        add_score(update.effective_user.id, 10)
        conn = get_db()
        c = conn.cursor()
        c.execute("DELETE FROM game_states WHERE chat_id=? AND game_type=?", (update.effective_chat.id, "sayi_tahmin"))
        conn.commit()
        conn.close()
    elif guess < num:
        await update.message.reply_text("⬆️ Daha büyük!")
    else:
        await update.message.reply_text("⬇️ Daha küçük!")

# ==================== SLOT VE PUAN SİSTEMİ ====================
async def cmd_uzat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user = get_user(user_id)
    now = datetime.now()
    
    # Reset daily limit if needed
    if user and user.get("extend_last_reset"):
        last_reset = datetime.fromisoformat(user["extend_last_reset"])
        if now.date() > last_reset.date():
            update_user(user_id, extend_used_today=0, extend_last_reset=now.isoformat())
            user["extend_used_today"] = 0
    
    used = user.get("extend_used_today", 0) if user else 0
    if used >= 2:
        await update.message.reply_text("⛔ 12 saatte sadece 2 defa uzat yapabilirsin!")
        return
    
    points = random.randint(1, 100)
    add_score(user_id, points)
    update_user(user_id, extend_used_today=used + 1, extend_last_reset=now.isoformat())
    await update.message.reply_text(f"🎰 Uzat! +{points} puan kazandın! (Bugün {used + 1}/2)")

async def cmd_slot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Kullanım: /slot <miktar> veya /slotall")
        return
    
    user_id = update.effective_user.id
    user = get_user(user_id)
    if not user:
        await update.message.reply_text("Önce /start yapın.")
        return
    
    try:
        if context.args[0].lower() == "all" or context.args[0].lower() == "slotall":
            bet = user["score"]
        else:
            bet = int(context.args[0])
    except:
        await update.message.reply_text("Geçerli bir miktar girin.")
        return
    
    if bet <= 0 or bet > user["score"]:
        await update.message.reply_text(f"❌ Geçersiz miktar. Puanın: {user['score']}")
        return
    
    # Başarı artırıcı varsa %20 bonus
    boost = user.get("slot_boost", 1.0)
    win_chance = 0.4 * boost  # %40 baz şans, boost ile %48'e kadar
    
    if random.random() < win_chance:
        multiplier = random.choice([2, 3])
        winnings = bet * multiplier
        add_score(user_id, winnings)
        await update.message.reply_text(f"🎰 SLOT KAZANDIN! {multiplier}x = +{winnings} puan!\nYeni puan: {user['score'] + winnings}")
    else:
        lose_score(user_id, bet)
        await update.message.reply_text(f"💔 SLOT KAYBETTİN! -{bet} puan\nKalan puan: {max(0, user['score'] - bet)}")

async def cmd_slotall(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.args = ["all"]
    await cmd_slot(update, context)

async def cmd_kaybettigimpuan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user = get_user(user_id)
    now = datetime.now()
    
    if user and user.get("daily_bonus_claimed"):
        last_claim = datetime.fromisoformat(user["daily_bonus_claimed"])
        if now.date() <= last_claim.date():
            await update.message.reply_text("⛔ Bu özelliği günde sadece 1 defa kullanabilirsin!")
            return
    
    if user and user.get("lost_score_recovery_used", 0) >= 1:
        update_user(user_id, lost_score_recovery_used=0)  # Reset for new day
    
    lost = user.get("total_score_lost", 0) if user else 0
    if lost <= 0:
        await update.message.reply_text("Henüz kaybettiğin puan yok!")
        return
    
    recovery = lost // 2
    add_score(user_id, recovery)
    update_user(user_id, daily_bonus_claimed=now.isoformat(), lost_score_recovery_used=1)
    await update.message.reply_text(f"💪 Kaybettiğin puanın yarısı geri geldi! +{recovery} puan")

async def cmd_basariartirici(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user = get_user(user_id)
    now = datetime.now()
    
    if user and user.get("daily_bonus_claimed"):
        last_claim = datetime.fromisoformat(user["daily_bonus_claimed"])
        if now.date() <= last_claim.date():
            await update.message.reply_text("⛔ Bu özelliği günde sadece 1 defa kullanabilirsin!")
            return
    
    update_user(user_id, slot_boost=1.2, daily_bonus_claimed=now.isoformat())
    await update.message.reply_text("🚀 Slot kazanma şansın %20 arttı! (1 gün geçerli)")

# ==================== PROMO KOD SİSTEMİ ====================
async def cmd_promoekle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        return
    if len(context.args) < 2:
        await update.message.reply_text("Kullanım: /promoekle <kod> <puan>")
        return
    code = context.args[0].upper()
    try:
        points = int(context.args[1])
    except:
        await update.message.reply_text("Geçerli bir puan girin.")
        return
    
    conn = get_db()
    c = conn.cursor()
    try:
        c.execute("INSERT INTO promo_codes (code, points, created_by) VALUES (?, ?, ?)",
                  (code, points, update.effective_user.id))
        conn.commit()
        conn.close()
        PROMO_CODES[code] = points
        await update.message.reply_text(f"✅ Promo kodu eklendi: {code} = {points} puan")
    except sqlite3.IntegrityError:
        await update.message.reply_text("Bu kod zaten var!")

async def cmd_promokullan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Kullanım: /promokullan <kod>")
        return
    code = context.args[0].upper()
    user_id = update.effective_user.id
    
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT points, usage_limit, used_count FROM promo_codes WHERE code=?", (code,))
    row = c.fetchone()
    if not row:
        conn.close()
        await update.message.reply_text("❌ Geçersiz promo kodu!")
        return
    
    points, limit, used = row
    if used >= limit:
        conn.close()
        await update.message.reply_text("❌ Bu kodun kullanım limiti dolmuş!")
        return
    
    c.execute("UPDATE promo_codes SET used_count = used_count + 1 WHERE code=?", (code,))
    conn.commit()
    conn.close()
    
    add_score(user_id, points)
    await update.message.reply_text(f"🎉 Promo kodu kullanıldı! +{points} puan")

# ==================== FİLTRE SİSTEMİ ====================
async def cmd_filtre_ekle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        return
    if not context.args:
        await update.message.reply_text("Kullanım: /filtre_ekle <kelime> | <cevap>")
        return
    full = " ".join(context.args)
    if "|" in full:
        keyword, response = full.split("|", 1)
    else:
        await update.message.reply_text("Kullanım: /filtre_ekle <kelime> | <cevap>")
        return
    
    keyword = keyword.strip().lower()
    response = response.strip()
    
    conn = get_db()
    c = conn.cursor()
    try:
        c.execute("INSERT INTO filters (keyword, response, added_by) VALUES (?, ?, ?)",
                  (keyword, response, update.effective_user.id))
        conn.commit()
        conn.close()
        await update.message.reply_text(f"✅ Filtre eklendi: '{keyword}' → '{response}'")
    except sqlite3.IntegrityError:
        await update.message.reply_text("Bu kelime için zaten filtre var!")

async def cmd_filtre_sil(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        return
    if not context.args:
        await update.message.reply_text("Kullanım: /filtre_sil <kelime>")
        return
    keyword = context.args[0].lower()
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM filters WHERE keyword=?", (keyword,))
    conn.commit()
    conn.close()
    await update.message.reply_text(f"✅ Filtre silindi: '{keyword}'")

async def cmd_siber(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action("typing")
    response = await ask_antoli("Siber güvenlikle ilgili eğitici bir soru sor ve cevabını ver.", max_tokens=300)
    await update.message.reply_text(response)

async def cmd_plankur(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Kullanım: /plankur <konu>")
        return
    prompt = " ".join(context.args)
    await update.message.chat.send_action("typing")
    response = await ask_antoli(f"Şu konu için detaylı bir plan yap: {prompt}", max_tokens=500)
    await update.message.reply_text(response)

async def cmd_yasakli_ekle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_user_is_admin(update, context):
        return
    if not context.args:
        await update.message.reply_text("Kelime girin: /yasakli_ekle <kelime>")
        return
    word = context.args[0].lower()
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("INSERT INTO banned_words (word, added_by) VALUES (?, ?)", (word, update.effective_user.id))
        conn.commit()
        conn.close()
        await update.message.reply_text(f"🚫 '{word}' yasaklı kelimelere eklendi.")
    except sqlite3.IntegrityError:
        await update.message.reply_text("Bu kelime zaten listede.")

async def cmd_yasakli_kelimeler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT word FROM banned_words")
    words = [r[0] for r in c.fetchall()]
    conn.close()
    if words:
        await update.message.reply_text("🚫 Yasaklı kelimeler:\n" + ", ".join(words))
    else:
        await update.message.reply_text("Yasaklı kelime yok.")

# ==================== MESAJ İŞLEME ====================
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    
    try:
        conn = get_db()
        c = conn.cursor()
        username = update.effective_user.username.lower() if update.effective_user.username else None
        c.execute("SELECT 1 FROM ignored_users WHERE chat_id=? AND (user_id=? OR username=?)",
                  (update.effective_chat.id, update.effective_user.id, username))
        ignored = c.fetchone()
        conn.close()
        if ignored:
            logger.info(f"Deleting message from ignored user: {update.effective_user.id} ({username})")
            try:
                await update.message.delete()
                logger.info(f"Message deleted successfully")
            except Exception as e:
                logger.warning(f"Ignored user delete failed: {e}")
            return
    except Exception as e:
        logger.error(f"Error checking ignored users: {e}")
    
    text = update.message.text or update.message.caption or ""
    if not text:
        return
    
    if not await check_flood(update, context):
        return
    
    text_lower = text.lower()
    
    # Filtre kontrolü
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT keyword, response FROM filters")
    filters_list = c.fetchall()
    conn.close()
    
    for keyword, response in filters_list:
        if keyword in text_lower:
            await update.message.reply_text(response)
            return
    
    # Yasaklı kelime kontrolü
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT word FROM banned_words")
    banned = [r[0] for r in c.fetchall()]
    conn.close()
    
    for word in banned:
        if word in text_lower:
            try:
                await update.message.delete()
                await update.message.reply_text(f"⚠️ {format_user_mention(update.effective_user)} yasaklı kelime kullandı! Uyarı verildi.", parse_mode=ParseMode.HTML)
                # Otomatik uyarı
                conn = get_db()
                c = conn.cursor()
                c.execute("INSERT INTO warning_history (user_id, warned_by, reason) VALUES (?, ?, ?)",
                          (update.effective_user.id, context.bot.id, f"Yasaklı kelime: {word}"))
                c.execute("UPDATE users SET warnings = warnings + 1 WHERE user_id=?", (update.effective_user.id,))
                conn.commit()
                c.execute("SELECT warnings FROM users WHERE user_id=?", (update.effective_user.id,))
                row = c.fetchone()
                wcount = row[0] if row else 0
                conn.close()
                
                if wcount >= 3:
                    try:
                        await context.bot.ban_chat_member(update.effective_chat.id, update.effective_user.id)
                        await update.message.reply_text("⛔ 3 uyarı - BANLANDIN!")
                    except:
                        pass
            except:
                pass
            return
    
    # Özel sorular
    if any(q in text_lower for q in ["botu kim hazırladı", "seni kim kodladı", "sahibin kim"]):
        await update.message.reply_text("Babamız katane arqeen 👑")
        return
    
    # Etiketlenmiş veya sohbete katılma
    if context.bot.username and f"@{context.bot.username.lower()}" in text_lower:
        prompt = text.replace(f"@{context.bot.username}", "").strip()
        if prompt:
            await update.message.chat.send_action("typing")
            response = await ask_antoli(prompt, user_id=update.effective_user.id)
            await update.message.reply_text(response)
    elif update.message.reply_to_message and update.message.reply_to_message.from_user.id == context.bot.id:
        await update.message.chat.send_action("typing")
        response = await ask_antoli(text, user_id=update.effective_user.id)
        await update.message.reply_text(response)
    # Rastgele sohbete katılma (%15 şans)
    elif random.random() < 0.15 and len(text) > 20:
        await update.message.chat.send_action("typing")
        response = await ask_antoli(f"Bu mesaja yanıt ver: {text}", user_id=update.effective_user.id, max_tokens=200)
        await update.message.reply_text(response)

async def greet_new_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.new_chat_members:
        return
    for member in update.message.new_chat_members:
        if member.id == context.bot.id:
            continue
        msg = f"🎉 Hoş geldin {format_user_mention(member)}! ASITEAM'e katıldığın için teşekkürler.\n📋 Kurallar: /kurallar\n💡 Yardım: /yardim"
        try:
            await update.message.chat.send_message(msg, parse_mode=ParseMode.HTML)
        except Exception as e:
            logger.warning(f"Greet message failed: {e}")
        conn = get_db()
        c = conn.cursor()
        c.execute("INSERT OR IGNORE INTO users (user_id, username, first_name, last_name, join_date) VALUES (?, ?, ?, ?, ?)",
                  (member.id, member.username, member.first_name, member.last_name, datetime.now().isoformat()))
        conn.commit()
        conn.close()

# ==================== ARKA PLAN GÖREVLERİ ====================
async def check_reminders(context: ContextTypes.DEFAULT_TYPE):
    conn = get_db()
    c = conn.cursor()
    now = datetime.now().isoformat()
    c.execute("SELECT id, user_id, chat_id, message FROM reminders WHERE remind_at <= ? AND is_triggered=0", (now,))
    for rid, uid, cid, msg in c.fetchall():
        try:
            await context.bot.send_message(chat_id=cid, text=f"⏰ HATIRLATICI: {msg}")
            c.execute("UPDATE reminders SET is_triggered=1 WHERE id=?", (rid,))
        except:
            pass
    conn.commit()
    conn.close()

async def check_alarms(context: ContextTypes.DEFAULT_TYPE):
    now = datetime.now()
    current = now.strftime("%H:%M")
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, user_id, chat_id, message, days_of_week, alarm_time FROM alarms WHERE is_active=1")
    for aid, uid, cid, msg, days, alarm_time in c.fetchall():
        if alarm_time and alarm_time[:5] == current:
            try:
                await context.bot.send_message(chat_id=cid, text=f"⏰ ALARM: {msg}")
            except:
                pass
    conn.close()

async def reset_daily_limits(context: ContextTypes.DEFAULT_TYPE):
    """Günlük limitleri sıfırla"""
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET slot_boost=1.0, lost_score_recovery_used=0")
    conn.commit()
    conn.close()

# ==================== ANA FONKSİYON ====================
def main():
    application = ApplicationBuilder().token(TELEGRAM_TOKEN).build()

    commands = [
        ("start", cmd_start, "Botu başlat"),
        ("yardim", cmd_yardim, "Yardım menüsü"),
        ("kurallar", cmd_kurallar, "Grup kuralları"),
        ("yapayzeka", cmd_yapayzeka, "AI'ya soru sor"),
        ("duygudegistir", cmd_duygudegistir, "Bot ruh halini değiştir"),
        ("ctf", cmd_ctf, "Siber güvenlik CTF sorusu"),
        ("cevap", cmd_cevap, "CTF cevabı gönder"),
        ("siralama", cmd_siralama, "Liderlik tablosu"),
        ("indir", cmd_indir, "YouTube'dan müzik indir"),
        ("temizle", cmd_temizle, "Mesajları sil"),
        ("dur", cmd_dur, "Silme işlemini durdur"),
        ("ban", cmd_ban, "Kullanıcı yasakla"),
        ("kick", cmd_kick, "Kullanıcı at"),
        ("mute", cmd_mute, "Kullanıcı sustur"),
        ("unmute", cmd_unmute, "Susturmayı kaldır"),
        ("alarm", cmd_alarm, "Alarm kur"),
        ("hatirlat", cmd_hatirlat, "Hatırlatıcı kur"),
        ("gunun_sozu", cmd_gunun_sozu, "Günün sözü"),
        ("ara", cmd_ara, "İnternette ara"),
        ("info", cmd_info, "Kullanıcı bilgisi"),
        ("bilgi", cmd_bilgi, "Bot hakkında"),
        ("uyar", cmd_uyar, "Uyarı ver"),
        ("not_ekle", cmd_not_ekle, "Not ekle"),
        ("notlar", cmd_notlar, "Notları gör"),
        ("oyun", cmd_oyun, "Sayı tahmin oyunu"),
        ("tahmin", cmd_tahmin, "Tahmin yap"),
        ("uzat", cmd_uzat, "12 saatte 2 defa puan kazan"),
        ("slot", cmd_slot, "Slot oyna"),
        ("slotall", cmd_slotall, "Tüm puanla slot oyna"),
        ("kaybettigimpuan", cmd_kaybettigimpuan, "Kaybettiğin puanı geri al"),
        ("basariartirici", cmd_basariartirici, "Slot şansını artır"),
        ("promoekle", cmd_promoekle, "Promo kodu ekle (admin)"),
        ("promokullan", cmd_promokullan, "Promo kodu kullan"),
        ("siber", cmd_siber, "Siber güvenlik sorusu"),
        ("plankur", cmd_plankur, "AI ile plan yap"),
        ("can0", cmd_can0, "Kullanıcının mesajlarını sil"),
        ("can1", cmd_can1, "Kullanıcının mesajlarını silmeyi durdur"),
        ("yasakli_ekle", cmd_yasakli_ekle, "Yasaklı kelime ekle"),
        ("yasakli_kelimeler", cmd_yasakli_kelimeler, "Yasaklı kelimeleri listele"),
        ("filtre_ekle", cmd_filtre_ekle, "Filtre ekle"),
        ("filtre_sil", cmd_filtre_sil, "Filtre sil"),
    ]

    for cmd, handler, desc in commands:
        application.add_handler(CommandHandler(cmd, handler))

    application.add_handler(MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, greet_new_member))
    application.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, handle_message))

    async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        logger.error(msg="Exception while handling an update:", exc_info=context.error)

    application.add_error_handler(error_handler)

    if application.job_queue:
        application.job_queue.run_repeating(check_reminders, interval=30, first=10)
        application.job_queue.run_repeating(check_alarms, interval=60, first=5)
        application.job_queue.run_repeating(reset_daily_limits, interval=86400, first=60)  # Her gün

    async def set_commands(app):
        bot_commands = [BotCommand(cmd, desc) for cmd, _, desc in commands]
        await app.bot.set_my_commands(bot_commands)

    application.post_init = set_commands
    logger.info("ASITEAM Bot antoli mod başlatılıyor... by katane arqeen")
    try:
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    except Exception as e:
        logger.error(f"Bot çalıştırılırken hata: {e}")
        print(f"Bot hatası: {e}. İnternet bağlantısını kontrol edin.")

if __name__ == "__main__":
    main()