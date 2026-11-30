from __future__ import annotations
import sqlite3
import json
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple
from pathlib import Path
from contextlib import contextmanager

from .models import (
    MemoryUnit,
    Association,
    STMEpisode,
    SensoryAttributes,
    ImageRef,
    PerceivedMemoryUnit,
    CharacterProfile,
    STMSummaryContext
)
from .time_perception import calculate_time_perception, apply_fuzziness_to_memory
import re

TAG_DELIMITERS_REGEX = re.compile(r'[\s_\-\(\)\[\]\{\}\.,;:!?\/\\\'\"`~@#$%^&*+=<>]+')
STRIP_ALL_NON_ALPHANUM_REGEX = re.compile(r'[^a-zA-Z0-9]+')

def expand_and_normalize_tags(name: str, existing_tags: List[str], new_tags: Optional[List[str]] = None) -> List[str]:
    """
    Normalizes and expands concept tags according to cognitive search rules:
    1. Removes all parentheses, spaces, hyphens, underscores, and punctuation from the
       concept name and adds that clean alphanumeric string to the tag list (e.g. 'Dog (Black Labrador)' -> 'dogblacklabrador').
    2. Breaks the concept name by those characters into individual words and adds them to tags (e.g. 'dog', 'black', 'labrador').
    3. Breaks all existing and new tags by those delimiter characters and adds the broken tokens (e.g. 'black-dog' -> 'black', 'dog').
    4. Adds the fully stripped alphanumeric version of each tag (e.g. 'blackdog').
    5. Normalizes all tags to lower-case, stripped, non-empty, and deduplicated.
    """
    result_tags: List[str] = []
    seen = set()

    def add_tag(t: str):
        clean = t.lower().strip()
        if clean and clean not in seen:
            seen.add(clean)
            result_tags.append(clean)

    # 1. Process concept name
    if name:
        # a. Remove all parentheses, spaces, hyphens, underscores, and punctuation
        stripped_name = STRIP_ALL_NON_ALPHANUM_REGEX.sub('', name).lower()
        if stripped_name:
            add_tag(stripped_name)

        # b. Break concept name by those characters into tokens
        for token in TAG_DELIMITERS_REGEX.split(name):
            if token:
                add_tag(token)

    # 2. Process all tags (existing + new)
    raw_tags = list(existing_tags or [])
    if new_tags:
        raw_tags.extend(new_tags)

    for raw_tag in raw_tags:
        if not raw_tag or not isinstance(raw_tag, str):
            continue

        # a. Add normalized original tag
        cleaned_original = raw_tag.lower().strip()
        if cleaned_original:
            add_tag(cleaned_original)

        # b. Break tag by delimiters
        tokens = [tok for tok in TAG_DELIMITERS_REGEX.split(raw_tag) if tok]
        for tok in tokens:
            add_tag(tok)

        # c. Stripped alphanumeric version
        stripped_tag = STRIP_ALL_NON_ALPHANUM_REGEX.sub('', raw_tag).lower()
        if stripped_tag:
            add_tag(stripped_tag)

    return result_tags

class BrainStorage:
    """
    SQLite-backed associative memory storage with Character Profile isolation.
    Supports Concept Units, Synaptic Connections, Short-Term Episodic Buffering,
    Active Profile State Persistence, and Graph Traversal.
    """
    def __init__(self, db_path: str):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _get_conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self):
        with self._get_conn() as conn:
            cursor = conn.cursor()
            
            # 1. Profiles Table
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS profiles (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT,
                created_at TEXT NOT NULL
            );
            """)

            # 2. System State (Stores active_profile_id)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS system_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """)

            # 3. Concept Memory Units (Neocortex)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS concepts (
                id TEXT NOT NULL,
                profile_id TEXT NOT NULL DEFAULT 'default',
                name TEXT NOT NULL,
                aliases TEXT NOT NULL,
                category TEXT NOT NULL,
                tags TEXT NOT NULL,
                sensory_attributes TEXT NOT NULL,
                opinion_and_story TEXT NOT NULL,
                images TEXT NOT NULL,
                emotional_valence REAL NOT NULL,
                importance REAL NOT NULL,
                access_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_accessed_at TEXT NOT NULL,
                PRIMARY KEY (profile_id, id)
            );
            """)

            # 4. Synaptic Associations (Edges)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS associations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id TEXT NOT NULL DEFAULT 'default',
                source_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                relation TEXT NOT NULL,
                weight REAL NOT NULL,
                bidirectional INTEGER NOT NULL DEFAULT 1,
                context TEXT,
                last_reinforced_at TEXT NOT NULL,
                UNIQUE(profile_id, source_id, target_id, relation)
            );
            """)

            # 5. Short-Term Memory Buffer (Hippocampus)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS stm_episodes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id TEXT NOT NULL DEFAULT 'default',
                timestamp TEXT NOT NULL,
                raw_content TEXT NOT NULL,
                sensory_context TEXT NOT NULL,
                images TEXT NOT NULL,
                tags TEXT NOT NULL,
                immediate_opinion TEXT,
                emotional_valence REAL NOT NULL,
                consolidated INTEGER NOT NULL DEFAULT 0
            );
            """)
            
            # Auto-migrate older databases if profile_id column is missing
            for table in ["concepts", "associations", "stm_episodes"]:
                cursor.execute(f"PRAGMA table_info({table})")
                cols = [r["name"] for r in cursor.fetchall()]
                if cols and "profile_id" not in cols:
                    cursor.execute(f"ALTER TABLE {table} ADD COLUMN profile_id TEXT NOT NULL DEFAULT 'default'")

            # 6. Background Sleep Tasks Table
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS sleep_tasks (
                task_id TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL,
                status TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                result_json TEXT,
                error TEXT
            );
            """)

            # Performance indexes
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_concepts_profile ON concepts(profile_id);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_assoc_profile_source ON associations(profile_id, source_id);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_assoc_profile_target ON associations(profile_id, target_id);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_stm_profile_consolidated ON stm_episodes(profile_id, consolidated);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_sleep_tasks_profile ON sleep_tasks(profile_id, started_at);")

            conn.commit()

    # ==========================================
    # Character Profile Management
    # ==========================================

    def get_active_profile_id(self) -> str:
        """Returns the currently active character profile ID."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT value FROM system_state WHERE key = 'active_profile_id'")
            row = cursor.fetchone()
            return row["value"] if row else "default"

    def set_active_profile(self, profile_id: str, name: Optional[str] = None, description: Optional[str] = None) -> CharacterProfile:
        """
        Switches the active character profile.
        Creates the profile if it does not exist yet.
        Persists across restarts until switched again.
        """
        profile_slug = profile_id.strip().lower()
        now = datetime.now().isoformat()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM profiles WHERE id = ?", (profile_slug,))
            row = cursor.fetchone()

            if not row:
                display_name = name or profile_slug.replace("_", " ").title()
                desc = description or f"Character profile for {display_name}"
                cursor.execute(
                    "INSERT INTO profiles (id, name, description, created_at) VALUES (?, ?, ?, ?)",
                    (profile_slug, display_name, desc, now)
                )
                profile = CharacterProfile(id=profile_slug, name=display_name, description=desc, created_at=now)
            else:
                profile = CharacterProfile(
                    id=row["id"],
                    name=row["name"],
                    description=row["description"],
                    created_at=row["created_at"]
                )

            # Persist active profile selection
            cursor.execute(
                "INSERT INTO system_state (key, value) VALUES ('active_profile_id', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (profile_slug,)
            )
            conn.commit()
            return profile

    def get_profile(self, profile_id: str) -> Optional[CharacterProfile]:
        """Fetch details of a specific character profile."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM profiles WHERE id = ?", (profile_id.strip().lower(),))
            row = cursor.fetchone()
            if not row:
                return None
            return CharacterProfile(
                id=row["id"],
                name=row["name"],
                description=row["description"],
                created_at=row["created_at"]
            )

    def list_profiles(self) -> List[Dict[str, Any]]:
        """List all profiles along with memory statistics and active marker."""
        active_id = self.get_active_profile_id()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM profiles ORDER BY name ASC")
            rows = cursor.fetchall()
            
            results = []
            for r in rows:
                pid = r["id"]
                cursor.execute("SELECT COUNT(*) as count FROM concepts WHERE profile_id = ?", (pid,))
                concept_count = cursor.fetchone()["count"]

                cursor.execute("SELECT COUNT(*) as count FROM associations WHERE profile_id = ?", (pid,))
                assoc_count = cursor.fetchone()["count"]

                cursor.execute("SELECT COUNT(*) as count FROM stm_episodes WHERE profile_id = ? AND consolidated = 0", (pid,))
                unconsolidated_stm = cursor.fetchone()["count"]

                results.append({
                    "id": pid,
                    "name": r["name"],
                    "description": r["description"],
                    "is_active": (pid == active_id),
                    "created_at": r["created_at"],
                    "stats": {
                        "concepts_count": concept_count,
                        "associations_count": assoc_count,
                        "pending_stm_episodes": unconsolidated_stm
                    }
                })
            return results

    def delete_profile(self, profile_id: str) -> bool:
        """Deletes a profile and all associated memories."""
        pid = profile_id.strip().lower()
        if pid == "default":
            # Don't delete default profile, just wipe memories
            self.clear_memory(profile_id="default", scope="everything")
            return True

        with self._get_conn() as conn:
            cursor = conn.cursor()
            self.clear_memory(profile_id=pid, scope="everything")
            cursor.execute("DELETE FROM profiles WHERE id = ?", (pid,))
            
            # If deleted active profile, reset active to default
            cursor.execute("SELECT value FROM system_state WHERE key = 'active_profile_id'")
            active = cursor.fetchone()
            if active and active["value"] == pid:
                cursor.execute("UPDATE system_state SET value = 'default' WHERE key = 'active_profile_id'")
            conn.commit()
            return True

    # ==========================================
    # Sleep Task Tracking (Async Workers)
    # ==========================================

    def record_sleep_task_start(self, task_id: str, profile_id: str) -> None:
        """Records the kickoff of an asynchronous sleep consolidation cycle."""
        now = datetime.now().isoformat()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO sleep_tasks (task_id, profile_id, status, started_at)
            VALUES (?, ?, 'running', ?)
            ON CONFLICT(task_id) DO UPDATE SET status='running', started_at=excluded.started_at;
            """, (task_id, profile_id.strip().lower(), now))
            conn.commit()

    def record_sleep_task_finish(
        self, 
        task_id: str, 
        profile_id: str, 
        result: Dict[str, Any], 
        error: Optional[str] = None
    ) -> None:
        """Records the completion or error of a background sleep task."""
        now = datetime.now().isoformat()
        status = "failed" if error else "completed"
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            UPDATE sleep_tasks 
            SET status = ?, finished_at = ?, result_json = ?, error = ?
            WHERE task_id = ?;
            """, (status, now, json.dumps(result), error, task_id))
            conn.commit()

    def get_latest_sleep_task(self, profile_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieves the latest sleep task record for a profile."""
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT * FROM sleep_tasks 
            WHERE profile_id = ? 
            ORDER BY started_at DESC 
            LIMIT 1;
            """, (target_profile,))
            row = cursor.fetchone()
            if not row:
                return None
            return {
                "task_id": row["task_id"],
                "profile_id": row["profile_id"],
                "status": row["status"],
                "started_at": row["started_at"],
                "finished_at": row["finished_at"],
                "result": json.loads(row["result_json"]) if row["result_json"] else None,
                "error": row["error"]
            }

    # ==========================================
    # Manual Memory Clearing
    # ==========================================

    def clear_memory(
        self, 
        profile_id: Optional[str] = None, 
        scope: str = "stm", 
        concept_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Manually clears memory based on requested scope.
        
        Args:
            profile_id: Target profile (defaults to active profile).
            scope:
                - 'stm': Wipes short-term episodic memory buffer only.
                - 'concept': Deletes a specific concept unit and its connected associations.
                - 'all_ltm': Deletes all long-term concept units and synaptic associations.
                - 'everything': Complete wipe of all STM, concepts, and associations for this profile.
            concept_id: Required when scope='concept'.
        """
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()

        with self._get_conn() as conn:
            cursor = conn.cursor()

            if scope == "stm":
                cursor.execute("DELETE FROM stm_episodes WHERE profile_id = ?", (target_profile,))
                deleted_count = cursor.rowcount
                conn.commit()
                return {
                    "status": "cleared",
                    "profile_id": target_profile,
                    "scope": "stm",
                    "message": f"Cleared {deleted_count} short-term memory episodes for profile '{target_profile}'."
                }

            elif scope == "concept":
                if not concept_id:
                    return {"status": "error", "message": "concept_id must be provided when scope='concept'."}
                
                cid = concept_id.strip().lower()
                cursor.execute("DELETE FROM concepts WHERE profile_id = ? AND id = ?", (target_profile, cid))
                concepts_deleted = cursor.rowcount

                cursor.execute("""
                DELETE FROM associations 
                WHERE profile_id = ? AND (source_id = ? OR target_id = ?)
                """, (target_profile, cid, cid))
                edges_deleted = cursor.rowcount
                conn.commit()

                return {
                    "status": "cleared",
                    "profile_id": target_profile,
                    "scope": "concept",
                    "concept_id": cid,
                    "message": f"Deleted concept '{cid}' ({concepts_deleted} unit, {edges_deleted} associations) for profile '{target_profile}'."
                }

            elif scope == "all_ltm":
                cursor.execute("DELETE FROM concepts WHERE profile_id = ?", (target_profile,))
                c_count = cursor.rowcount
                cursor.execute("DELETE FROM associations WHERE profile_id = ?", (target_profile,))
                a_count = cursor.rowcount
                conn.commit()
                return {
                    "status": "cleared",
                    "profile_id": target_profile,
                    "scope": "all_ltm",
                    "message": f"Wiped Long-Term Memory ({c_count} concepts, {a_count} associations) for profile '{target_profile}'."
                }

            elif scope == "everything":
                cursor.execute("DELETE FROM concepts WHERE profile_id = ?", (target_profile,))
                c_count = cursor.rowcount
                cursor.execute("DELETE FROM associations WHERE profile_id = ?", (target_profile,))
                a_count = cursor.rowcount
                cursor.execute("DELETE FROM stm_episodes WHERE profile_id = ?", (target_profile,))
                s_count = cursor.rowcount
                conn.commit()
                return {
                    "status": "cleared",
                    "profile_id": target_profile,
                    "scope": "everything",
                    "message": f"Complete memory wipe for profile '{target_profile}' ({c_count} concepts, {a_count} associations, {s_count} STM episodes)."
                }

            else:
                return {
                    "status": "error", 
                    "message": f"Invalid scope '{scope}'. Supported scopes: 'stm', 'concept', 'all_ltm', 'everything'."
                }

    def delete_concept(self, concept_id: str, profile_id: Optional[str] = None) -> Dict[str, Any]:
        """Deletes a specific concept memory unit and cleans up its connected synaptic associations."""
        return self.clear_memory(profile_id=profile_id, scope="concept", concept_id=concept_id)

    # ==========================================
    # Concept Unit Operations (Profile-Scoped)
    # ==========================================

    def save_concept(self, unit: MemoryUnit, profile_id: Optional[str] = None) -> None:
        """Create or update a concept memory unit for the specified or active profile."""
        target_profile = (profile_id or unit.profile_id or self.get_active_profile_id()).strip().lower()
        now = datetime.now().isoformat()
        
        # Expand and normalize tags from concept name and breaking delimiter characters
        unit.tags = expand_and_normalize_tags(unit.name, unit.tags)

        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO concepts (
                id, profile_id, name, aliases, category, tags, sensory_attributes,
                opinion_and_story, images, emotional_valence, importance,
                access_count, created_at, updated_at, last_accessed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(profile_id, id) DO UPDATE SET
                name=excluded.name,
                aliases=excluded.aliases,
                category=excluded.category,
                tags=excluded.tags,
                sensory_attributes=excluded.sensory_attributes,
                opinion_and_story=excluded.opinion_and_story,
                images=excluded.images,
                emotional_valence=excluded.emotional_valence,
                importance=excluded.importance,
                access_count=excluded.access_count,
                updated_at=excluded.updated_at;
            """, (
                unit.id.strip().lower(),
                target_profile,
                unit.name,
                json.dumps(unit.aliases),
                unit.category,
                json.dumps(unit.tags),
                json.dumps(unit.sensory_attributes.model_dump()),
                unit.opinion_and_story,
                json.dumps([img.model_dump() for img in unit.images]),
                unit.emotional_valence,
                unit.importance,
                unit.access_count,
                unit.created_at,
                now,
                unit.last_accessed_at
            ))
            conn.commit()

    def add_tags_to_concept(self, concept_id: str, new_tags: List[str], profile_id: Optional[str] = None) -> Optional[MemoryUnit]:
        """
        Adds new tags to an existing concept, automatically expanding them
        by breaking delimiter characters and incorporating the concept name.
        """
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        unit = self.get_concept(concept_id, profile_id=target_profile, touch=False)
        if not unit:
            return None
        
        unit.tags = expand_and_normalize_tags(unit.name, unit.tags, new_tags)
        self.save_concept(unit, profile_id=target_profile)
        return unit

    def normalize_all_concept_tags(self, profile_id: Optional[str] = None) -> int:
        """
        Re-scans and enriches tags for all concepts in the profile (or entire database).
        """
        with self._get_conn() as conn:
            cursor = conn.cursor()
            if profile_id:
                cursor.execute("SELECT * FROM concepts WHERE profile_id = ?", (profile_id.strip().lower(),))
            else:
                cursor.execute("SELECT * FROM concepts")
            rows = cursor.fetchall()
            
            count = 0
            for row in rows:
                unit = self._row_to_memory_unit(row)
                new_tags = expand_and_normalize_tags(unit.name, unit.tags)
                if set(new_tags) != set(unit.tags):
                    cursor.execute(
                        "UPDATE concepts SET tags = ? WHERE profile_id = ? AND id = ?",
                        (json.dumps(new_tags), unit.profile_id, unit.id)
                    )
                    count += 1
            conn.commit()
            return count

    def get_concept(self, concept_id: str, profile_id: Optional[str] = None, touch: bool = True) -> Optional[MemoryUnit]:
        """Fetch raw concept unit for the active or given profile."""
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        cid = concept_id.strip().lower()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM concepts WHERE profile_id = ? AND id = ?", (target_profile, cid))
            row = cursor.fetchone()
            if not row:
                return None

            if touch:
                cursor.execute("""
                    UPDATE concepts 
                    SET access_count = access_count + 1, last_accessed_at = ? 
                    WHERE profile_id = ? AND id = ?
                """, (datetime.now().isoformat(), target_profile, cid))
                conn.commit()

            return self._row_to_memory_unit(row)

    def get_perceived_concept(self, concept_id: str, profile_id: Optional[str] = None, touch: bool = True) -> Optional[PerceivedMemoryUnit]:
        """
        Retrieves a concept formatted with human-like fuzzy time decay.
        """
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        unit = self.get_concept(concept_id, profile_id=target_profile, touch=touch)
        if not unit:
            return None

        # Determine fuzzy time & clarity
        perceived_time, fuzziness = calculate_time_perception(unit.created_at, unit.importance)
        
        # Soften sensory attributes and story if old & low importance
        sensory_dict, story_text = apply_fuzziness_to_memory(
            unit.sensory_attributes.model_dump(),
            unit.opinion_and_story,
            fuzziness,
            unit.importance
        )

        # Get connected concepts summary
        associations = self.get_associations(concept_id, profile_id=target_profile, min_weight=0.2)
        connected_summary = []
        for a in associations:
            other_id = a.target_id if a.source_id == unit.id else a.source_id
            connected_summary.append(f"{a.relation} -> {other_id} (weight: {a.weight:.2f})")

        return PerceivedMemoryUnit(
            id=unit.id,
            profile_id=target_profile,
            name=unit.name,
            aliases=unit.aliases,
            category=unit.category,
            tags=unit.tags,
            sensory_attributes=SensoryAttributes(**sensory_dict),
            opinion_and_story=story_text,
            images=unit.images,
            emotional_valence=unit.emotional_valence,
            importance=unit.importance,
            connected_concepts_summary=connected_summary,
            perceived_time=perceived_time,
            fuzziness=fuzziness
        )

    # ==========================================
    # Association / Synaptic Operations
    # ==========================================

    def add_association(self, assoc: Association, profile_id: Optional[str] = None) -> None:
        """Create or reinforce an association between two concepts for the profile."""
        target_profile = (profile_id or assoc.profile_id or self.get_active_profile_id()).strip().lower()
        s_id = assoc.source_id.strip().lower()
        t_id = assoc.target_id.strip().lower()
        now = datetime.now().isoformat()

        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT weight FROM associations 
            WHERE profile_id = ? AND source_id = ? AND target_id = ? AND relation = ?
            """, (target_profile, s_id, t_id, assoc.relation))
            row = cursor.fetchone()

            if row:
                current_weight = float(row["weight"])
                boosted = min(1.0, current_weight + 0.15 * (1.0 - current_weight))
                cursor.execute("""
                UPDATE associations 
                SET weight = ?, last_reinforced_at = ?, context = COALESCE(?, context)
                WHERE profile_id = ? AND source_id = ? AND target_id = ? AND relation = ?
                """, (boosted, now, assoc.context, target_profile, s_id, t_id, assoc.relation))
            else:
                cursor.execute("""
                INSERT INTO associations (
                    profile_id, source_id, target_id, relation, weight, bidirectional, context, last_reinforced_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    target_profile,
                    s_id,
                    t_id,
                    assoc.relation,
                    assoc.weight,
                    1 if assoc.bidirectional else 0,
                    assoc.context,
                    now
                ))
            conn.commit()

    def get_associations(self, concept_id: str, profile_id: Optional[str] = None, min_weight: float = 0.0) -> List[Association]:
        """Fetch all connections for a concept within the target profile."""
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        cid = concept_id.strip().lower()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT * FROM associations 
            WHERE profile_id = ? 
              AND (source_id = ? OR (target_id = ? AND bidirectional = 1))
              AND weight >= ?
            ORDER BY weight DESC;
            """, (target_profile, cid, cid, min_weight))
            rows = cursor.fetchall()
            return [self._row_to_association(r) for r in rows]

    def get_all_concepts(self, profile_id: Optional[str] = None) -> List[MemoryUnit]:
        """Fetch all concept units for the active or given character profile."""
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM concepts WHERE profile_id = ? ORDER BY importance DESC, access_count DESC", (target_profile,))
            rows = cursor.fetchall()
            return [self._row_to_memory_unit(r) for r in rows]

    def get_all_associations(self, profile_id: Optional[str] = None) -> List[Association]:
        """Fetch all synaptic associations for the active or given character profile."""
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM associations WHERE profile_id = ? ORDER BY weight DESC", (target_profile,))
            rows = cursor.fetchall()
            return [self._row_to_association(r) for r in rows]

    def get_all_stm_episodes(self, profile_id: Optional[str] = None, limit: int = 100) -> List[STMEpisode]:
        """Fetch recent STM episodes (both consolidated and pending) for a profile."""
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM stm_episodes WHERE profile_id = ? ORDER BY id DESC LIMIT ?",
                (target_profile, limit)
            )
            rows = cursor.fetchall()
            return [self._row_to_stm_episode(r) for r in rows]

    def get_graph_data(self, profile_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Retrieves complete graph and memory visualization payload for a character profile.
        Returns:
        - profile: profile metadata and active status
        - nodes: all concepts with perceived time, fuzzy clarity, sensory traits, opinions, images
        - links: all associations with source, target, relation, weight, bidirectional, context
        - fatigue: current fatigue status & sleep urgency
        - sleep_task: latest background sleep task status
        - stats: counts of concepts, associations, STM episodes
        """
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        profile = self.get_profile(target_profile)
        concepts = self.get_all_concepts(target_profile)
        associations = self.get_all_associations(target_profile)
        fatigue = self.get_fatigue_status(target_profile)
        latest_task = self.get_latest_sleep_task(target_profile)
        
        nodes = []
        for c in concepts:
            perceived_time, fuzziness = calculate_time_perception(c.created_at, c.importance)
            sensory_dict, story_text = apply_fuzziness_to_memory(
                c.sensory_attributes.model_dump(),
                c.opinion_and_story,
                fuzziness,
                c.importance
            )
            nodes.append({
                "id": c.id,
                "name": c.name,
                "aliases": c.aliases,
                "category": c.category,
                "tags": c.tags,
                "importance": c.importance,
                "emotional_valence": c.emotional_valence,
                "access_count": c.access_count,
                "created_at": c.created_at,
                "perceived_time": perceived_time,
                "fuzziness": fuzziness,
                "opinion_and_story": story_text,
                "sensory_attributes": sensory_dict,
                "images": [img.model_dump() for img in c.images]
            })

        links = []
        for a in associations:
            links.append({
                "source": a.source_id,
                "target": a.target_id,
                "relation": a.relation,
                "weight": a.weight,
                "bidirectional": a.bidirectional,
                "context": a.context or ""
            })

        return {
            "profile": {
                "id": target_profile,
                "name": profile.name if profile else target_profile.title(),
                "description": profile.description if profile else "",
                "is_active": (target_profile == self.get_active_profile_id())
            },
            "nodes": nodes,
            "links": links,
            "fatigue": fatigue,
            "sleep_task": latest_task,
            "stats": {
                "concepts_count": len(nodes),
                "associations_count": len(links),
                "unconsolidated_stm_count": fatigue["unconsolidated_memories_count"]
            }
        }

    # ==========================================
    # Concept Deduplication, Merging & Synaptic Healing
    # ==========================================

    def merge_concepts(
        self,
        primary_id: str,
        duplicate_ids: List[str],
        profile_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Merges one or more duplicate concept units into a single canonical concept unit.
        1. Fuses tags (union, lowercase, deduplicated).
        2. Fuses aliases (union, including duplicate names and IDs).
        3. Enriches sensory attributes (synthesizes new details without overwriting).
        4. Synthesizes companion narrative stories and reflections.
        5. Combines and deduplicates attached images.
        6. Preserves maximum importance and sums access counts (Hebbian accumulation).
        7. Rewires all incoming & outgoing synaptic associations to primary_id.
        8. Combines duplicate associations by reinforcing weight and deletes self-loops.
        9. Purges duplicate concept records from the database.
        """
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        p_id = primary_id.strip().lower()
        clean_dups = [d.strip().lower() for d in duplicate_ids if d.strip().lower() and d.strip().lower() != p_id]

        if not clean_dups:
            return {"status": "noop", "message": "No duplicate concept IDs provided to merge."}

        primary = self.get_concept(p_id, profile_id=target_profile, touch=False)
        if not primary:
            return {"status": "error", "message": f"Primary concept '{p_id}' not found in profile '{target_profile}'."}

        merged_ids = []
        rewired_edges = 0
        fused_edges = 0

        # Accumulate tags, aliases, images
        all_tags = set(t.lower() for t in primary.tags)
        all_aliases = set(primary.aliases)
        seen_images = {img.path_or_url: img for img in primary.images}
        sensory_dict = primary.sensory_attributes.model_dump()
        story_lines = [primary.opinion_and_story.strip()] if primary.opinion_and_story.strip() else []
        max_importance = primary.importance
        total_access = primary.access_count

        for d_id in clean_dups:
            dup = self.get_concept(d_id, profile_id=target_profile, touch=False)
            if not dup:
                continue

            merged_ids.append(d_id)
            # 1. Tags
            all_tags.update(t.lower() for t in dup.tags)

            # 2. Aliases (include duplicate's name and ID as alternative names)
            all_aliases.update(dup.aliases)
            all_aliases.add(dup.name)
            all_aliases.add(dup.id)

            # 3. Images
            for img in dup.images:
                if img.path_or_url not in seen_images:
                    seen_images[img.path_or_url] = img

            # 4. Importance & Access Count
            max_importance = max(max_importance, dup.importance)
            total_access += dup.access_count

            # 5. Sensory details
            dup_sensory = dup.sensory_attributes.model_dump()
            for sense_key in ["visual", "auditory", "olfactory", "tactile", "temperature"]:
                p_val = sensory_dict.get(sense_key)
                d_val = dup_sensory.get(sense_key)
                if d_val:
                    if not p_val:
                        sensory_dict[sense_key] = d_val
                    elif d_val.lower() not in p_val.lower():
                        sensory_dict[sense_key] = f"{p_val}; also recalled: {d_val}"

            # 6. Story & Opinion
            if dup.opinion_and_story and dup.opinion_and_story.strip():
                dup_story = dup.opinion_and_story.strip()
                if dup_story.lower() not in primary.opinion_and_story.lower():
                    story_lines.append(f"[Replayed memory trace]: {dup_story}")

        if not merged_ids:
            return {"status": "noop", "message": "None of the specified duplicate concepts exist."}

        # Update primary concept
        primary.tags = sorted(list(all_tags))
        primary.aliases = sorted(list(set(a for a in all_aliases if a.lower() != primary.name.lower() and a.lower() != p_id)))
        primary.images = list(seen_images.values())
        primary.importance = max_importance
        primary.access_count = total_access
        primary.sensory_attributes = SensoryAttributes(**sensory_dict)
        primary.opinion_and_story = "\n\n".join(story_lines)
        primary.updated_at = datetime.now().isoformat()
        self.save_concept(primary, profile_id=target_profile)

        # Rewire Synaptic Associations
        with self._get_conn() as conn:
            cursor = conn.cursor()
            
            # Fetch all edges involving duplicate IDs
            placeholders = ",".join("?" for _ in merged_ids)
            cursor.execute(f"""
                SELECT * FROM associations 
                WHERE profile_id = ? AND (source_id IN ({placeholders}) OR target_id IN ({placeholders}))
            """, [target_profile] + merged_ids + merged_ids)
            dup_edges = cursor.fetchall()

            for edge in dup_edges:
                e_id = edge["id"]
                s = edge["source_id"]
                t = edge["target_id"]
                rel = edge["relation"]
                w = float(edge["weight"])
                bidir = edge["bidirectional"]
                ctx_text = edge["context"]

                new_s = p_id if s in merged_ids else s
                new_t = p_id if t in merged_ids else t

                # If self-loop, delete edge
                if new_s == new_t:
                    cursor.execute("DELETE FROM associations WHERE id = ?", (e_id,))
                    rewired_edges += 1
                    continue

                # Check if edge (new_s, new_t, rel) already exists in primary
                cursor.execute("""
                    SELECT id, weight FROM associations 
                    WHERE profile_id = ? AND source_id = ? AND target_id = ? AND relation = ?
                """, (target_profile, new_s, new_t, rel))
                existing_edge = cursor.fetchone()

                if existing_edge and existing_edge["id"] != e_id:
                    # Fuse edge by boosting weight
                    old_w = float(existing_edge["weight"])
                    boosted_w = min(1.0, old_w + 0.15 * (1.0 - old_w))
                    cursor.execute(
                        "UPDATE associations SET weight = ?, last_reinforced_at = ? WHERE id = ?",
                        (boosted_w, datetime.now().isoformat(), existing_edge["id"])
                    )
                    cursor.execute("DELETE FROM associations WHERE id = ?", (e_id,))
                    fused_edges += 1
                else:
                    cursor.execute("""
                        UPDATE associations 
                        SET source_id = ?, target_id = ?, last_reinforced_at = ? 
                        WHERE id = ?
                    """, (new_s, new_t, datetime.now().isoformat(), e_id))
                    rewired_edges += 1

            # Delete duplicate concept records
            cursor.execute(f"DELETE FROM concepts WHERE profile_id = ? AND id IN ({placeholders})", [target_profile] + merged_ids)
            conn.commit()

        return {
            "status": "merged",
            "profile_id": target_profile,
            "primary_id": p_id,
            "merged_ids": merged_ids,
            "edges_rewired": rewired_edges,
            "edges_fused": fused_edges,
            "message": f"Successfully merged {len(merged_ids)} duplicate concepts into '{p_id}' ({rewired_edges} edges rewired, {fused_edges} fused)."
        }

    def detect_and_fuse_duplicates(
        self,
        profile_id: Optional[str] = None,
        tag_similarity_threshold: float = 0.70
    ) -> Dict[str, Any]:
        """
        Scans all concept units in the profile and automatically merges detected duplicates:
        - Exact alias overlap (concept A's name/id in concept B's aliases).
        - Normalized token overlap in same category.
        - High tag Jaccard similarity (>= tag_similarity_threshold) in same category.
        """
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        concepts = self.get_all_concepts(target_profile)
        if len(concepts) < 2:
            return {"status": "noop", "merged_groups_count": 0, "details": "Fewer than 2 concepts; no duplicates possible."}

        merged_count = 0
        merge_log = []
        already_merged = set()

        for i in range(len(concepts)):
            c1 = concepts[i]
            if c1.id in already_merged:
                continue

            dups_for_c1 = []
            c1_tags = set(t.lower() for t in c1.tags)
            c1_aliases = set(a.lower() for a in c1.aliases)
            c1_tokens = set(c1.id.lower().replace("_", " ").split())

            for j in range(i + 1, len(concepts)):
                c2 = concepts[j]
                if c2.id in already_merged:
                    continue

                c2_tags = set(t.lower() for t in c2.tags)
                c2_aliases = set(a.lower() for a in c2.aliases)
                c2_tokens = set(c2.id.lower().replace("_", " ").split())

                is_duplicate = False
                reason = ""

                # Check 1: Direct name or ID in aliases
                if c1.name.lower() in c2_aliases or c1.id in c2_aliases:
                    is_duplicate = True
                    reason = f"Alias match: '{c1.name}' found in aliases of '{c2.id}'"
                elif c2.name.lower() in c1_aliases or c2.id in c1_aliases:
                    is_duplicate = True
                    reason = f"Alias match: '{c2.name}' found in aliases of '{c1.id}'"
                
                # Check 2: Same category + exact name
                elif c1.category == c2.category and c1.name.strip().lower() == c2.name.strip().lower():
                    is_duplicate = True
                    reason = f"Identical name and category: '{c1.name}'"

                # Check 3: High token containment in ID / name within same category
                elif c1.category == c2.category and len(c1_tokens & c2_tokens) >= 2 and (
                    len(c1_tokens & c2_tokens) / max(len(c1_tokens), len(c2_tokens)) >= 0.65
                ):
                    is_duplicate = True
                    reason = f"Token overlap ({len(c1_tokens & c2_tokens)} shared tokens)"

                # Check 4: High Tag Jaccard similarity in same category
                elif c1.category == c2.category and len(c1_tags) >= 2 and len(c2_tags) >= 2:
                    jaccard = len(c1_tags & c2_tags) / len(c1_tags | c2_tags)
                    if jaccard >= tag_similarity_threshold:
                        is_duplicate = True
                        reason = f"Tag similarity: {jaccard:.2f} Jaccard overlap"

                if is_duplicate:
                    dups_for_c1.append((c2, reason))

            if dups_for_c1:
                # Decide canonical primary: prefer higher access count, then higher importance, then earlier creation
                candidates = [c1] + [d[0] for d in dups_for_c1]
                candidates.sort(key=lambda c: (c.access_count, c.importance, -len(c.created_at)), reverse=True)
                primary = candidates[0]
                duplicates = [c for c in candidates if c.id != primary.id]

                dup_ids = [d.id for d in duplicates]
                res = self.merge_concepts(primary.id, dup_ids, profile_id=target_profile)
                if res.get("status") == "merged":
                    merged_count += len(dup_ids)
                    merge_log.append({
                        "primary_id": primary.id,
                        "merged_ids": dup_ids,
                        "reasons": [d[1] for d in dups_for_c1]
                    })
                    for d in duplicates:
                        already_merged.add(d.id)

        return {
            "status": "completed",
            "profile_id": target_profile,
            "duplicates_merged": merged_count,
            "merge_groups": merge_log,
            "message": f"Deduplication completed for '{target_profile}': {merged_count} duplicate concepts fused."
        }

    def bridge_disjointed_memories(
        self,
        profile_id: Optional[str] = None,
        min_shared_tags: int = 2
    ) -> Dict[str, Any]:
        """
        Detects isolated concept nodes or fragmented clusters and bridges them via shared tags.
        Mimics human cognitive spreading activation that connects related thoughts.
        """
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        concepts = self.get_all_concepts(target_profile)
        associations = self.get_all_associations(target_profile)

        # Build existing adjacency map
        connected_pairs = set()
        for a in associations:
            connected_pairs.add((a.source_id, a.target_id))
            if a.bidirectional:
                connected_pairs.add((a.target_id, a.source_id))

        bridged_count = 0
        new_synapses = []

        # Find disconnected / isolated concepts (degree 0 or 1) and link them to best matching concepts
        for i in range(len(concepts)):
            c1 = concepts[i]
            c1_tags = set(t.lower() for t in c1.tags)
            if not c1_tags:
                continue

            for j in range(i + 1, len(concepts)):
                c2 = concepts[j]
                c2_tags = set(t.lower() for t in c2.tags)
                if not c2_tags:
                    continue

                # If already connected, skip
                if (c1.id, c2.id) in connected_pairs or (c2.id, c1.id) in connected_pairs:
                    continue

                shared = c1_tags & c2_tags
                if len(shared) >= min_shared_tags:
                    weight = round(min(0.85, 0.45 + 0.12 * len(shared)), 2)
                    rel = "associated_context" if c1.category != c2.category else "co_category_relation"
                    context = f"Synaptic bridge formed via shared tags: {', '.join(sorted(shared))}"

                    assoc = Association(
                        profile_id=target_profile,
                        source_id=c1.id,
                        target_id=c2.id,
                        relation=rel,
                        weight=weight,
                        bidirectional=True,
                        context=context
                    )
                    self.add_association(assoc, profile_id=target_profile)
                    connected_pairs.add((c1.id, c2.id))
                    connected_pairs.add((c2.id, c1.id))
                    bridged_count += 1
                    new_synapses.append(f"{c1.id} <-> {c2.id} ({rel}, weight: {weight})")

        return {
            "status": "completed",
            "profile_id": target_profile,
            "synaptic_bridges_formed": bridged_count,
            "bridges": new_synapses[:10],
            "message": f"Graph healing completed for '{target_profile}': formed {bridged_count} synaptic bridges between disjointed concepts."
        }

    def search_by_tags(
        self, 
        query_tags: List[str], 
        profile_id: Optional[str] = None,
        limit: int = 5, 
        category: Optional[str] = None
    ) -> List[Tuple[PerceivedMemoryUnit, float]]:
        """
        Searches memory units matching a list of tags within the active character profile.
        Case-insensitive and resilient to spaces, hyphens, underscores, parentheses, and punctuation.
        """
        if not query_tags:
            return []

        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        
        # Expand and normalize query tags (case-insensitive, tokenized, and stripped)
        normalized_query_tags: set[str] = set()
        for q in query_tags:
            if not q or not isinstance(q, str):
                continue
            q_low = q.lower().strip()
            if q_low:
                normalized_query_tags.add(q_low)
            for tok in TAG_DELIMITERS_REGEX.split(q):
                tok_clean = tok.lower().strip()
                if tok_clean:
                    normalized_query_tags.add(tok_clean)
            stripped_q = STRIP_ALL_NON_ALPHANUM_REGEX.sub('', q).lower()
            if stripped_q:
                normalized_query_tags.add(stripped_q)

        if not normalized_query_tags:
            return []
        
        with self._get_conn() as conn:
            cursor = conn.cursor()
            query = "SELECT * FROM concepts WHERE profile_id = ?"
            params: list[Any] = [target_profile]
            if category:
                query += " AND category = ?"
                params.append(category)

            cursor.execute(query, params)
            rows = cursor.fetchall()

            scored_candidates: List[Tuple[MemoryUnit, float]] = []

            for row in rows:
                unit = self._row_to_memory_unit(row)
                unit_tags = set(t.lower().strip() for t in unit.tags)

                alias_tokens = set()
                for a in unit.aliases:
                    alias_tokens.add(a.lower().strip())
                    for tok in TAG_DELIMITERS_REGEX.split(a):
                        if tok:
                            alias_tokens.add(tok.lower().strip())
                    stripped_a = STRIP_ALL_NON_ALPHANUM_REGEX.sub('', a).lower()
                    if stripped_a:
                        alias_tokens.add(stripped_a)

                name_tokens = set()
                name_tokens.add(unit.name.lower().strip())
                for tok in TAG_DELIMITERS_REGEX.split(unit.name):
                    if tok:
                        name_tokens.add(tok.lower().strip())
                stripped_name = STRIP_ALL_NON_ALPHANUM_REGEX.sub('', unit.name).lower()
                if stripped_name:
                    name_tokens.add(stripped_name)

                id_tokens = set()
                id_tokens.add(unit.id.lower().strip())
                for tok in TAG_DELIMITERS_REGEX.split(unit.id):
                    if tok:
                        id_tokens.add(tok.lower().strip())

                all_concept_tokens = unit_tags | alias_tokens | name_tokens | id_tokens

                overlap = normalized_query_tags.intersection(all_concept_tokens)
                if not overlap:
                    continue

                overlap_count = len(overlap)
                total_query_count = len(normalized_query_tags)

                coverage_score = overlap_count / total_query_count
                union_count = len(normalized_query_tags.union(unit_tags))
                jaccard = overlap_count / union_count if union_count > 0 else 0
                access_boost = min(1.0, unit.access_count / 15.0)

                final_score = (
                    0.55 * coverage_score + 
                    0.20 * jaccard + 
                    0.15 * unit.importance + 
                    0.10 * access_boost
                )
                scored_candidates.append((unit, final_score))

            scored_candidates.sort(key=lambda x: x[1], reverse=True)
            top_matches = scored_candidates[:limit]

            results: List[Tuple[PerceivedMemoryUnit, float]] = []
            for unit, score in top_matches:
                perceived = self.get_perceived_concept(unit.id, profile_id=target_profile, touch=True)
                if perceived:
                    results.append((perceived, round(score, 3)))

            return results

    def traverse_memory(
        self, 
        start_concept_id: str, 
        profile_id: Optional[str] = None,
        depth: int = 1, 
        min_weight: float = 0.2
    ) -> Dict[str, Any]:
        """
        Traverses connected concept units starting from a root concept within the active profile.
        """
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        cid = start_concept_id.strip().lower()

        root = self.get_perceived_concept(cid, profile_id=target_profile, touch=True)
        if not root:
            return {"error": f"Concept '{start_concept_id}' not found in profile '{target_profile}'."}

        visited_concepts = {cid: root}
        visited_edges: List[Dict[str, Any]] = []
        queue = [(cid, 0)]

        while queue:
            curr_id, curr_depth = queue.pop(0)
            if curr_depth >= depth:
                continue

            associations = self.get_associations(curr_id, profile_id=target_profile, min_weight=min_weight)
            for a in associations:
                neighbor_id = a.target_id if a.source_id == curr_id else a.source_id
                visited_edges.append({
                    "from": a.source_id,
                    "to": a.target_id,
                    "relation": a.relation,
                    "weight": round(a.weight, 2),
                    "context": a.context
                })

                if neighbor_id not in visited_concepts:
                    neighbor_unit = self.get_perceived_concept(neighbor_id, profile_id=target_profile, touch=False)
                    if neighbor_unit:
                        visited_concepts[neighbor_id] = neighbor_unit
                        queue.append((neighbor_id, curr_depth + 1))

        return {
            "profile_id": target_profile,
            "root_concept": cid,
            "traversal_depth": depth,
            "connected_concepts": {k: v.model_dump() for k, v in visited_concepts.items()},
            "connections": visited_edges
        }

    # ==========================================
    # Short-Term Memory (STM) Buffer
    # ==========================================

    def save_stm_episode(self, episode: STMEpisode, profile_id: Optional[str] = None) -> int:
        """Stores a high-detail episodic interaction in the STM buffer for the target profile."""
        target_profile = (profile_id or episode.profile_id or self.get_active_profile_id()).strip().lower()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO stm_episodes (
                profile_id, timestamp, raw_content, sensory_context, images, tags,
                immediate_opinion, emotional_valence, consolidated
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0);
            """, (
                target_profile,
                episode.timestamp,
                episode.raw_content,
                json.dumps(episode.sensory_context.model_dump()),
                json.dumps([img.model_dump() for img in episode.images]),
                json.dumps(episode.tags),
                episode.immediate_opinion,
                episode.emotional_valence
            ))
            conn.commit()
            return cursor.lastrowid or 0

    def get_unconsolidated_stm(self, profile_id: Optional[str] = None, limit: int = 50) -> List[STMEpisode]:
        """Fetches pending raw episodic logs for sleep consolidation for the active profile."""
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT * FROM stm_episodes 
            WHERE profile_id = ? AND consolidated = 0 
            ORDER BY id ASC 
            LIMIT ?;
            """, (target_profile, limit))
            rows = cursor.fetchall()
            episodes = []
            for r in rows:
                episodes.append(STMEpisode(
                    id=r["id"],
                    profile_id=r["profile_id"],
                    timestamp=r["timestamp"],
                    raw_content=r["raw_content"],
                    sensory_context=SensoryAttributes(**json.loads(r["sensory_context"])),
                    images=[ImageRef(**img) for img in json.loads(r["images"])],
                    tags=json.loads(r["tags"]),
                    immediate_opinion=r["immediate_opinion"],
                    emotional_valence=r["emotional_valence"],
                    consolidated=bool(r["consolidated"])
                ))
            return episodes

    def mark_stm_consolidated(self, episode_ids: List[int]) -> None:
        """Flags episodes as consolidated once synthesized into LTM."""
        if not episode_ids:
            return
        with self._get_conn() as conn:
            cursor = conn.cursor()
            placeholders = ",".join("?" for _ in episode_ids)
            cursor.execute(f"UPDATE stm_episodes SET consolidated = 1 WHERE id IN ({placeholders})", episode_ids)
            conn.commit()

    def get_fatigue_status(self, profile_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Computes the current tiredness and sleep urgency of the companion based on STM accumulation.
        """
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        unconsolidated = self.get_unconsolidated_stm(profile_id=target_profile, limit=100)
        count = len(unconsolidated)

        if count == 0:
            fatigue_score = 0.05
            urgency = "alert"
            sleep_cue = "I feel completely refreshed, alert, and ready for whatever comes next."
        elif count <= 3:
            fatigue_score = round(0.15 + count * 0.08, 2)
            urgency = "alert"
            sleep_cue = "I'm feeling wide awake and energized."
        elif count <= 7:
            fatigue_score = round(0.40 + (count - 3) * 0.08, 2)
            urgency = "pleasant_drowsiness"
            sleep_cue = "My mind is beginning to feel comfortably full from today. A pleasant drowsiness is starting to settle in."
        elif count <= 12:
            fatigue_score = round(0.70 + (count - 7) * 0.05, 2)
            urgency = "tired"
            sleep_cue = "I'm feeling quite tired and mentally full. It's getting harder to retain new details. I should really sleep soon so my brain can organize everything."
        else:
            fatigue_score = 1.0
            urgency = "exhausted_needs_sleep"
            sleep_cue = "I am deeply exhausted and mentally overwhelmed! My thoughts feel heavy and scattered. I urgently need to sleep so my brain can consolidate memories!"

        return {
            "fatigue_score": fatigue_score,
            "fatigue_percentage": int(fatigue_score * 100),
            "sleep_urgency": urgency,
            "sleep_urge_cue": sleep_cue,
            "unconsolidated_memories_count": count
        }

    def get_stm_summary(self, profile_id: Optional[str] = None) -> STMSummaryContext:
        """
        Instantly computes a high-density, compact short-term memory startup context for the LLM.
        Summarizes:
        - What the character was recently up to / doing
        - Fuzzy recency of last activity
        - Current mood & recent thoughts
        - Brain fatigue score and sleep necessity (grows with STM size)
        - Ready-to-inject micro context block (<100 tokens).
        """
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        profile = self.get_profile(target_profile)
        char_name = profile.name if profile else target_profile.replace("_", " ").title()

        fatigue = self.get_fatigue_status(target_profile)
        count = fatigue["unconsolidated_memories_count"]
        fatigue_score = fatigue["fatigue_score"]
        urgency = fatigue["sleep_urgency"]
        sleep_cue = fatigue["sleep_urge_cue"]

        unconsolidated = self.get_unconsolidated_stm(profile_id=target_profile, limit=100)

        # 2. Activity and Recent Recaps
        if count == 0:
            what_doing = "Resting quietly, observing surroundings with a clear mind."
            recent_activities = ["Just woke up from a deep, restorative sleep."]
            last_active_time = "just now"
            current_mood = "peaceful & attentive"
        else:
            latest = unconsolidated[-1]
            last_active_time, _ = calculate_time_perception(latest.timestamp)
            
            raw_text = latest.raw_content.strip()
            current_mood = latest.immediate_opinion or ("positive" if latest.emotional_valence > 0.2 else ("uneasy/guarded" if latest.emotional_valence < -0.2 else "thoughtful"))
            
            first_sentence = raw_text.split(".")[0].strip()
            if len(first_sentence) > 90:
                first_sentence = first_sentence[:87] + "..."
            what_doing = first_sentence

            recent_activities = []
            for ep in unconsolidated[-3:]:
                ep_time, _ = calculate_time_perception(ep.timestamp)
                snippet = ep.raw_content.split(".")[0].strip()
                if len(snippet) > 70:
                    snippet = snippet[:67] + "..."
                recent_activities.append(f"{snippet} ({ep_time})")

        # Check if consolidation is currently running
        latest_task = self.get_latest_sleep_task(target_profile)
        is_sleeping = bool(latest_task and latest_task.get("status") == "running")
        status_line = "Sleeping & Consolidating (Background)" if is_sleeping else "Active"

        # 3. Micro Context Block (<100 tokens)
        pct = int(fatigue_score * 100)
        fatigue_label = urgency.replace("_", " ").title()
        context_block = (
            f"[STARTUP STM CONTEXT - CHARACTER: {char_name}]\n"
            f"- Status: {status_line} | Mental Fatigue: {pct}% ({fatigue_label})\n"
            f"- Last Activity: {what_doing} [{last_active_time}]\n"
            f"- Current Mindset: \"{current_mood}\"\n"
            f"- Sleep Necessity: {sleep_cue} ({count} unconsolidated memories pending)"
        )
        if is_sleeping and latest_task:
            context_block += f"\n- Note: Background sleep consolidation task '{latest_task['task_id']}' is currently in progress."

        return STMSummaryContext(
            character_id=target_profile,
            character_name=char_name,
            what_character_was_doing=what_doing,
            recent_activity_summary=recent_activities,
            last_active_time=last_active_time,
            current_mood=current_mood,
            unconsolidated_episode_count=count,
            fatigue_score=fatigue_score,
            sleep_urgency=urgency,
            sleep_urge_cue=sleep_cue,
            concise_context_block=context_block
        )

    # ==========================================
    # Background Sleep Task Tracking
    # ==========================================

    def record_sleep_task_start(self, task_id: str, profile_id: str) -> None:
        """Records the kickoff of a background sleep consolidation task."""
        now = datetime.now().isoformat()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO sleep_tasks (task_id, profile_id, status, started_at) VALUES (?, ?, 'running', ?)",
                (task_id, profile_id, now)
            )
            conn.commit()

    def record_sleep_task_finish(
        self,
        task_id: str,
        status: str,
        result_dict: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None
    ) -> None:
        """Updates a background sleep task once completed or failed."""
        now = datetime.now().isoformat()
        res_json = json.dumps(result_dict) if result_dict else None
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE sleep_tasks SET status = ?, finished_at = ?, result_json = ?, error = ? WHERE task_id = ?",
                (status, now, res_json, error, task_id)
            )
            conn.commit()

    def get_sleep_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves details of a specific sleep task."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM sleep_tasks WHERE task_id = ?", (task_id,))
            row = cursor.fetchone()
            if not row:
                return None
            return {
                "task_id": row["task_id"],
                "profile_id": row["profile_id"],
                "status": row["status"],
                "started_at": row["started_at"],
                "finished_at": row["finished_at"],
                "result": json.loads(row["result_json"]) if row["result_json"] else None,
                "error": row["error"]
            }

    def get_latest_sleep_task(self, profile_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Retrieves the most recent sleep consolidation task for a character profile."""
        target_profile = (profile_id or self.get_active_profile_id()).strip().lower()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM sleep_tasks WHERE profile_id = ? ORDER BY started_at DESC LIMIT 1",
                (target_profile,)
            )
            row = cursor.fetchone()
            if not row:
                return None
            return {
                "task_id": row["task_id"],
                "profile_id": row["profile_id"],
                "status": row["status"],
                "started_at": row["started_at"],
                "finished_at": row["finished_at"],
                "result": json.loads(row["result_json"]) if row["result_json"] else None,
                "error": row["error"]
            }

    # ==========================================
    # Internal Helpers
    # ==========================================

    def _row_to_memory_unit(self, row: sqlite3.Row) -> MemoryUnit:
        return MemoryUnit(
            id=row["id"],
            profile_id=row["profile_id"],
            name=row["name"],
            aliases=json.loads(row["aliases"]),
            category=row["category"],
            tags=json.loads(row["tags"]),
            sensory_attributes=SensoryAttributes(**json.loads(row["sensory_attributes"])),
            opinion_and_story=row["opinion_and_story"],
            images=[ImageRef(**img) for img in json.loads(row["images"])],
            emotional_valence=row["emotional_valence"],
            importance=row["importance"],
            access_count=row["access_count"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_accessed_at=row["last_accessed_at"]
        )

    def _row_to_association(self, row: sqlite3.Row) -> Association:
        return Association(
            profile_id=row["profile_id"],
            source_id=row["source_id"],
            target_id=row["target_id"],
            relation=row["relation"],
            weight=row["weight"],
            bidirectional=bool(row["bidirectional"]),
            context=row["context"],
            last_reinforced_at=row["last_reinforced_at"]
        )

    def _row_to_stm_episode(self, row: sqlite3.Row) -> STMEpisode:
        return STMEpisode(
            id=row["id"],
            profile_id=row["profile_id"],
            timestamp=row["timestamp"],
            raw_content=row["raw_content"],
            sensory_context=SensoryAttributes(**json.loads(row["sensory_context"])),
            images=[ImageRef(**img) for img in json.loads(row["images"])],
            tags=json.loads(row["tags"]),
            immediate_opinion=row["immediate_opinion"],
            emotional_valence=row["emotional_valence"],
            consolidated=bool(row["consolidated"])
        )
