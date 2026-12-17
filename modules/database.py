import sqlite3
import threading
from datetime import datetime
from typing import List, Dict, Any, Optional
from config import DB_PATH

class Database:
    _instance = None
    _lock = threading.Lock()

    def __init__(self):
        self.db_path = DB_PATH
        self._init_db()

    @classmethod
    def get_instance(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS articles (
                url TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                source TEXT NOT NULL,
                category TEXT NOT NULL,
                summary TEXT,
                published_at TEXT,
                discovered_at TEXT NOT NULL,
                status TEXT DEFAULT 'discovered'
            )
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                article_url TEXT,
                title TEXT NOT NULL,
                hook TEXT,
                script TEXT,
                audio_path TEXT,
                subtitles_path TEXT,
                video_path TEXT,
                storage_url TEXT,
                youtube_id TEXT,
                youtube_url TEXT,
                instagram_id TEXT,
                instagram_url TEXT,
                facebook_id TEXT,
                facebook_url TEXT,
                sheet_synced INTEGER DEFAULT 0,
                status TEXT DEFAULT 'queued',
                error_message TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (article_url) REFERENCES articles(url)
            )
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS system_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                level TEXT NOT NULL,
                module TEXT NOT NULL,
                message TEXT NOT NULL
            )
            """)

            # Auto-migrate any new columns
            for col in [
                "facebook_id",
                "facebook_url",
                "ig_storage_url",
                "ig_video_path",
                "source_type",
                "podcast_url",
                "clip_range",
                "language_mode",
                "thumbnail_path",
                "thumbnail_url",
            ]:
                try:
                    cursor.execute(f"ALTER TABLE videos ADD COLUMN {col} TEXT;")
                except Exception:
                    pass

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS podcast_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    youtube_url TEXT NOT NULL,
                    video_id TEXT,
                    title TEXT,
                    channel TEXT,
                    style TEXT DEFAULT 'VOX_COLLAGE',
                    audio_mode TEXT DEFAULT 'both',
                    language TEXT DEFAULT 'auto',
                    start_sec INTEGER,
                    end_sec INTEGER,
                    status TEXT DEFAULT 'queued',
                    error_message TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)

            cursor.execute("""
                UPDATE videos
                SET status = 'completed',
                    updated_at = CURRENT_TIMESTAMP
                WHERE status = 'rendered'
                  AND youtube_url LIKE 'http%'
                  AND (instagram_url LIKE 'http%' OR facebook_url LIKE 'http%')
            """)

            conn.commit()

    def log(self, level: str, module: str, message: str):
        now = datetime.utcnow().isoformat()
        try:
            with self.get_connection() as conn:
                conn.execute(
                    "INSERT INTO system_logs (timestamp, level, module, message) VALUES (?, ?, ?, ?)",
                    (now, level.upper(), module, str(message))
                )
                conn.commit()
        except Exception as e:
            print(f"Failed to write log: {e}")

    # Articles
    def article_exists(self, url: str) -> bool:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM articles WHERE url = ?", (url,))
            return cursor.fetchone() is not None

    def insert_article(self, article: Dict[str, Any]) -> bool:
        if self.article_exists(article["url"]):
            return False
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO articles (url, title, source, category, summary, published_at, discovered_at, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    article["url"],
                    article["title"],
                    article["source"],
                    article.get("category", "Cybersecurity"),
                    article.get("summary", ""),
                    article.get("published_at", now),
                    now,
                    "discovered"
                )
            )
            conn.commit()
            return True

    def get_pending_articles(self, limit: int = 5, category: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            if category:
                cursor.execute(
                    "SELECT * FROM articles WHERE status = 'discovered' AND category LIKE ? ORDER BY discovered_at DESC LIMIT ?",
                    (f"%{category}%", limit)
                )
            else:
                cursor.execute(
                    "SELECT * FROM articles WHERE status = 'discovered' ORDER BY discovered_at DESC LIMIT ?",
                    (limit,)
                )
            return [dict(row) for row in cursor.fetchall()]

    def get_article(self, url: str) -> Optional[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM articles WHERE url = ?", (url,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def update_article_status(self, url: str, status: str):
        with self.get_connection() as conn:
            conn.execute("UPDATE articles SET status = ? WHERE url = ?", (status, url))
            conn.commit()

    def get_completed_categories_today(self, date_prefix: Optional[str] = None) -> List[str]:
        """Returns list of categories for videos completed today to enforce 1 AI + 1 Cybersecurity split."""
        if not date_prefix:
            date_prefix = datetime.now().strftime("%Y-%m-%d")
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT a.category FROM videos v
                LEFT JOIN articles a ON v.article_url = a.url
                WHERE v.status = 'completed'
                  AND (v.source_type IS NULL OR v.source_type != 'podcast')
                  AND (v.created_at LIKE ? OR v.updated_at LIKE ?)
                """,
                (f"{date_prefix}%", f"{date_prefix}%")
            )
            return [row[0] for row in cursor.fetchall() if row[0]]

    # Videos
    def create_video_job(self, title: str, article_url: Optional[str] = None) -> int:
        now = datetime.utcnow().isoformat()
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO videos (article_url, title, status, created_at, updated_at)
                VALUES (?, ?, 'queued', ?, ?)
                """,
                (article_url, title, now, now)
            )
            conn.commit()
            return cursor.lastrowid

    def update_video(self, video_id: int, **kwargs):
        kwargs["updated_at"] = datetime.utcnow().isoformat()
        set_clauses = [f"{k} = ?" for k in kwargs.keys()]
        values = list(kwargs.values())
        values.append(video_id)

        sql = f"UPDATE videos SET {', '.join(set_clauses)} WHERE id = ?"
        with self.get_connection() as conn:
            conn.execute(sql, values)
            conn.commit()

    def get_video(self, video_id: int) -> Optional[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM videos WHERE id = ?", (video_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def delete_video(self, video_id: int) -> bool:
        """Deletes a video job record from the database."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM videos WHERE id = ?", (video_id,))
            conn.commit()
            return cursor.rowcount > 0

    def get_all_videos(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM videos ORDER BY id DESC LIMIT ?", (limit,))
            return [dict(row) for row in cursor.fetchall()]

    def get_unsynced_videos(self) -> List[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM videos WHERE sheet_synced = 0 AND status = 'uploaded'")
            return [dict(row) for row in cursor.fetchall()]

    def get_recent_logs(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM system_logs ORDER BY id DESC LIMIT ?", (limit,))
            return [dict(row) for row in cursor.fetchall()]

    def get_completed_videos_count_today(self, date_prefix: Optional[str] = None) -> int:
        """Counts how many completed non-podcast videos were created/published on a given date (default: today)."""
        if not date_prefix:
            date_prefix = datetime.now().strftime("%Y-%m-%d")
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT COUNT(*) FROM videos
                WHERE status = 'completed'
                  AND (source_type IS NULL OR source_type != 'podcast')
                  AND (created_at LIKE ? OR updated_at LIKE ?)
                """,
                (f"{date_prefix}%", f"{date_prefix}%")
            )
            row = cursor.fetchone()
            return row[0] if row else 0

    def get_completed_podcast_shorts_count_today(self, date_prefix: Optional[str] = None) -> int:
        """Counts completed podcast shorts created/published on a given date (separate from AI/Cyber news cap)."""
        if not date_prefix:
            date_prefix = datetime.now().strftime("%Y-%m-%d")
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT COUNT(*) FROM videos
                WHERE status = 'completed'
                  AND source_type = 'podcast'
                  AND (created_at LIKE ? OR updated_at LIKE ?)
                """,
                (f"{date_prefix}%", f"{date_prefix}%")
            )
            row = cursor.fetchone()
            return int(row[0]) if row else 0

    def has_processed_podcast_video(self, video_id: str) -> bool:
        """Returns True if a YouTube video_id already has a non-failed podcast short row."""
        if not video_id:
            return False
        pattern = f"%{video_id}%"
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT 1 FROM videos
                WHERE source_type = 'podcast'
                  AND (podcast_url LIKE ? OR article_url LIKE ?)
                  AND (status IS NULL OR status NOT IN ('error', 'failed'))
                LIMIT 1
                """,
                (pattern, pattern),
            )
            return cursor.fetchone() is not None

    def get_daily_video_slot(self, job_id: int) -> Optional[int]:
        """
        Returns the 0-based ordinal slot of `job_id` among non-failed videos created on the same day
        (0 = 1st video of the day, 1 = 2nd video of the day, ...), or None if no matching DB row exists.
        """
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT created_at FROM videos WHERE id = ?", (job_id,))
            row = cursor.fetchone()
            if not row or not row["created_at"]:
                return None
            day_prefix = str(row["created_at"])[:10]
            cursor.execute(
                """
                SELECT COUNT(*) FROM videos
                WHERE created_at LIKE ? AND id < ?
                  AND (source_type IS NULL OR source_type != 'podcast')
                  AND (status IS NULL OR status NOT IN ('error', 'failed'))
                """,
                (f"{day_prefix}%", job_id),
            )
            cnt_row = cursor.fetchone()
            return int(cnt_row[0]) if cnt_row else 0

    def get_stats(self) -> Dict[str, int]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM articles")
            total_articles = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM videos")
            total_videos = cursor.fetchone()[0]

            cursor.execute(
                """
                SELECT COUNT(*) FROM videos
                WHERE status = 'uploaded'
                   OR youtube_url LIKE 'http%'
                   OR instagram_url LIKE 'http%'
                   OR facebook_url LIKE 'http%'
                """
            )
            total_published = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM videos WHERE status = 'queued' OR status = 'rendering'")
            active_jobs = cursor.fetchone()[0]

            return {
                "total_articles": total_articles,
                "total_videos": total_videos,
                "total_published": total_published,
                "active_jobs": active_jobs
            }

    # --- Podcast Auto-Post Queue Helpers ---
    def add_podcast_to_queue(
        self,
        youtube_url: str,
        video_id: str = "",
        title: str = "",
        channel: str = "",
        style: str = "VOX_COLLAGE",
        audio_mode: str = "both",
        language: str = "auto",
        start_sec: Optional[int] = None,
        end_sec: Optional[int] = None,
    ) -> int:
        """Adds a YouTube podcast link to the scheduled 2x/day queue."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cursor.execute(
                """
                INSERT INTO podcast_queue (
                    youtube_url, video_id, title, channel, style, audio_mode,
                    language, start_sec, end_sec, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)
                """,
                (
                    youtube_url.strip(),
                    (video_id or "").strip(),
                    (title or "").strip(),
                    (channel or "").strip(),
                    style or "VOX_COLLAGE",
                    audio_mode or "both",
                    language or "auto",
                    start_sec,
                    end_sec,
                    now_str,
                    now_str,
                ),
            )
            conn.commit()
            return int(cursor.lastrowid)

    def get_podcast_queue(self, status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Lists queued/processed podcast links ordered newest-pending-first."""
        with self.get_connection() as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            if status:
                cursor.execute(
                    "SELECT * FROM podcast_queue WHERE status = ? ORDER BY id ASC LIMIT ?",
                    (status, limit),
                )
            else:
                cursor.execute(
                    "SELECT * FROM podcast_queue ORDER BY CASE WHEN status='queued' THEN 0 WHEN status='processing' THEN 1 ELSE 2 END, id ASC LIMIT ?",
                    (limit,),
                )
            return [dict(r) for r in cursor.fetchall()]

    def get_next_queued_podcast(self) -> Optional[Dict[str, Any]]:
        """Returns the oldest 'queued' item from podcast_queue, if any."""
        rows = self.get_podcast_queue(status="queued", limit=1)
        return rows[0] if rows else None

    def update_podcast_queue_item(
        self,
        item_id: int,
        status: Optional[str] = None,
        title: Optional[str] = None,
        error_message: Optional[str] = None,
    ):
        """Updates status/title/error_message on a queued podcast item."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            fields = ["updated_at = ?"]
            values: List[Any] = [datetime.now().strftime("%Y-%m-%d %H:%M:%S")]
            if status is not None:
                fields.append("status = ?")
                values.append(status)
            if title is not None:
                fields.append("title = ?")
                values.append(title)
            if error_message is not None:
                fields.append("error_message = ?")
                values.append(error_message)
            values.append(item_id)
            cursor.execute(
                f"UPDATE podcast_queue SET {', '.join(fields)} WHERE id = ?",
                tuple(values),
            )
            conn.commit()

    def delete_podcast_queue_item(self, item_id: int) -> bool:
        """Removes a queued podcast entry by id."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM podcast_queue WHERE id = ?", (item_id,))
            conn.commit()
            return cursor.rowcount > 0

db = Database.get_instance()

