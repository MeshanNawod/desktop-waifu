from __future__ import annotations
import json
import logging
import re
import threading
import uuid
from typing import List, Dict, Any, Optional
from typing import Callable

from .models import (
    MemoryUnit,
    Association,
    STMEpisode,
    SensoryAttributes,
    ImageRef
)
from .storage import BrainStorage

logger = logging.getLogger("MemoryConsolidation")

CONSOLIDATION_SYSTEM_PROMPT = """You are the Memory Consolidation Center of an AI companion's brain (analogous to the hippocampus-to-neocortex transfer during NREM/REM sleep).

Your task:
Analyze recent raw short-term memory episodes (conversations, sensory observations, immediate thoughts).
Transform these episodes into structured Long-Term Memory Concept Units and Synaptic Associations.

Guidelines:
1. Concept Deduplication & Merging (CRITICAL):
   - Review the provided "Existing Long-Term Concepts Catalog" carefully.
   - If an episode describes an already known entity, place, animal, person, or object, DO NOT create a new duplicate concept!
   - Instead, reuse the existing concept's "id", enrich its "tags", add new "aliases", update sensory traits, and synthesize the new experience into "opinion_and_story".
   - If you spot existing concepts in the catalog that are duplicates or fragments of the same entity (e.g. 'black_dog' and 'dog_neighbor_black'), output an explicit merge directive in "fusions".
2. Concept Units:
   - For truly novel concepts, create a new concept with a clean slug ID (e.g. 'dog_neighbor_black', 'flower_blue_stinky', 'backyard').
   - Provide searchable tags for each concept (e.g. ['dog', 'black', 'fierce', 'neighbor', 'scary', 'animal']).
   - Extract sensory traits: visual, auditory, olfactory (smells), tactile (touch), temperature (hot/cold).
   - "opinion_and_story": Crucial! Write the companion's personal opinion, feelings, and related story in its own first-person voice ('I felt terrified when I heard...').
   - Evaluate emotional_valence (-1.0 to +1.0) and importance (0.0 to 1.0).
3. Synaptic Associations & Bridging:
   - Connect related concepts together (e.g. 'dog_neighbor_black' -> 'instance_of' -> 'dog', or 'flower_blue_stinky' -> 'located_in' -> 'backyard').
   - Ensure new concepts are connected to existing concepts from the catalog so the memory graph remains coherent and not disjointed.
   - Assign initial synaptic weights (0.5 to 0.95).

Output ONLY valid JSON matching this schema:
{
  "concepts": [
    {
      "id": "existing_or_new_slug_id",
      "name": "Human Friendly Name",
      "aliases": ["alt name 1", "alt name 2"],
      "category": "entity | location | animal | plant | object | abstract",
      "tags": ["tag1", "tag2"],
      "sensory_attributes": {
        "visual": "...",
        "auditory": "...",
        "olfactory": "...",
        "tactile": "...",
        "temperature": "..."
      },
      "opinion_and_story": "First-person story and reflection...",
      "emotional_valence": 0.0,
      "importance": 0.7
    }
  ],
  "associations": [
    {
      "source_id": "concept_1",
      "target_id": "concept_2",
      "relation": "relation_name",
      "weight": 0.8,
      "context": "reason for connection"
    }
  ],
  "fusions": [
    {
      "primary_id": "canonical_concept_id",
      "duplicate_ids": ["duplicate_concept_id"],
      "reason": "Why these concepts are duplicates"
    }
  ]
}
"""

class SleepConsolidator:
    """
    Manages the sleep consolidation cycle. `llm(system_prompt, user_prompt) -> text` is her own brain
    (a local open model or Gemini); if it fails the heuristic fallback keeps every memory.
    """
    def __init__(self, storage: BrainStorage, llm: Callable[[str, str], str] | None = None):
        self.storage = storage
        self.llm = llm

    def run_sleep_cycle(self, profile_id: Optional[str] = None, max_episodes: int = 20) -> Dict[str, Any]:
        """
        Executes the sleep consolidation cycle for the specified (or active) character profile:
        1. Fetches pending unconsolidated STM episodes.
        2. Calls LM Studio local model to summarize and extract concept units + associations.
        3. Updates LTM concepts and reinforces synaptic links for this character.
        4. Marks processed episodes as consolidated.
        """
        target_profile = (profile_id or self.storage.get_active_profile_id()).strip().lower()
        episodes = self.storage.get_unconsolidated_stm(profile_id=target_profile, limit=max_episodes)
        if not episodes:
            return {
                "status": "rested",
                "profile_id": target_profile,
                "message": f"No new short-term memories to consolidate for '{target_profile}'. The companion had a peaceful sleep.",
                "concepts_updated": 0,
                "associations_formed": 0
            }

        # Gather episode texts and linked images
        episode_summaries = []
        collected_images: Dict[str, List[ImageRef]] = {}

        for ep in episodes:
            summary = f"[Episode #{ep.id} at {ep.timestamp}]\n"
            summary += f"Content: {ep.raw_content}\n"
            if ep.tags:
                summary += f"Tags: {', '.join(ep.tags)}\n"
            if ep.immediate_opinion:
                summary += f"Immediate thought: {ep.immediate_opinion}\n"
            if ep.sensory_context.model_dump(exclude_none=True):
                summary += f"Sensory context: {ep.sensory_context.model_dump(exclude_none=True)}\n"
            episode_summaries.append(summary)

            if ep.images:
                # Store images to associate with concepts
                for img in ep.images:
                    for t in ep.tags:
                        collected_images.setdefault(t.lower(), []).append(img)

        prompt_content = "\n---\n".join(episode_summaries)

        # Build compact catalog of existing long-term concepts for deduplication context
        existing_concepts = self.storage.get_all_concepts(profile_id=target_profile)
        catalog_lines = []
        for c in existing_concepts[:40]:
            catalog_lines.append(f"- ID: '{c.id}' | Name: '{c.name}' | Category: '{c.category}' | Tags: {c.tags} | Aliases: {c.aliases}")
        catalog_str = "\n".join(catalog_lines) if catalog_lines else "None (Long-Term Memory is currently empty)."

        user_prompt = (
            f"Existing Long-Term Concepts Catalog:\n{catalog_str}\n\n"
            f"---\nRecent Short-Term Episodes to Consolidate:\n{prompt_content}\n\n"
            f"Consolidate these short-term experiences into long-term memory units. "
            f"Reuse existing concept IDs where applicable to avoid duplicates. "
            f"If duplicate concepts exist in the catalog, output explicit merge directives in 'fusions'. "
            f"Ensure new concepts form synaptic associations with existing concepts."
        )
        
        # Call LM Studio (using whatever preset/options are configured in LM Studio)
        try:
            if self.llm is None:
                raise RuntimeError("no brain available")
            raw_text = (self.llm(CONSOLIDATION_SYSTEM_PROMPT, user_prompt) or "").strip()
            # reasoning models sometimes think out loud first
            raw_text = re.sub(r"<think>[\s\S]*?</think>", "", raw_text).strip()

            # Clean markdown code blocks if the model wrapped the JSON
            if "```json" in raw_text:
                raw_text = raw_text.split("```json")[1].split("```")[0].strip()
            elif "```" in raw_text:
                raw_text = raw_text.split("```")[1].split("```")[0].strip()

            # Extract json using regex
            json_match = re.search(r'(\{[\s\S]*\})', raw_text)
            if json_match:
                result_data = json.loads(json_match.group(1))
            else:
                result_data = json.loads(raw_text)

        except Exception as e:
            logger.warning(f"Brain call failed during sleep ({e}). Using heuristic consolidation fallback.")
            result_data = self._heuristic_fallback_consolidation(episodes, profile_id=target_profile)

        # Apply to storage
        concepts_created = 0
        associations_created = 0

        for c_data in result_data.get("concepts", []):
            cid = c_data.get("id") or c_data.get("name", "").lower().replace(" ", "_")
            existing = self.storage.get_concept(cid, profile_id=target_profile, touch=False)
            
            # Carry over any images matching tags
            c_tags = [t.lower() for t in c_data.get("tags", [])]
            relevant_images = []
            for tag in c_tags:
                if tag in collected_images:
                    relevant_images.extend(collected_images[tag])
            
            # Combine with existing images and metadata if updating an existing concept
            if existing:
                all_images = existing.images + relevant_images
                seen_paths = set()
                unique_images = []
                for img in all_images:
                    if img.path_or_url not in seen_paths:
                        seen_paths.add(img.path_or_url)
                        unique_images.append(img)

                # Fuse tags and aliases
                c_tags = sorted(list(set(existing.tags) | set(c_tags)))
                aliases = sorted(list(set(existing.aliases) | set(c_data.get("aliases", []))))

                # Merge sensory
                existing_sensory = existing.sensory_attributes.model_dump()
                new_sensory = c_data.get("sensory_attributes", {})
                if isinstance(new_sensory, dict):
                    for k, v in new_sensory.items():
                        if v and not existing_sensory.get(k):
                            existing_sensory[k] = v
                sensory = SensoryAttributes(**existing_sensory)

                # Weave narrative story
                new_story = (c_data.get("opinion_and_story") or "").strip()
                if new_story and new_story.lower() not in existing.opinion_and_story.lower():
                    story = f"{existing.opinion_and_story}\n\n[Recent experience reflection]: {new_story}"
                else:
                    story = existing.opinion_and_story

                importance = max(existing.importance, float(c_data.get("importance", 0.5)))
                access_count = existing.access_count + 1
                created_at = existing.created_at
            else:
                unique_images = relevant_images
                aliases = c_data.get("aliases", [])
                sensory_info = c_data.get("sensory_attributes", {})
                sensory = SensoryAttributes(**sensory_info) if isinstance(sensory_info, dict) else SensoryAttributes()
                story = c_data.get("opinion_and_story", "")
                importance = float(c_data.get("importance", 0.5))
                access_count = 0
                created_at = episodes[0].timestamp

            # Merge or create concept
            unit = MemoryUnit(
                id=cid,
                profile_id=target_profile,
                name=c_data.get("name", cid),
                aliases=aliases,
                category=c_data.get("category", "entity"),
                tags=c_tags,
                sensory_attributes=sensory,
                opinion_and_story=story,
                images=unique_images,
                emotional_valence=float(c_data.get("emotional_valence", 0.0)),
                importance=importance,
                access_count=access_count,
                created_at=created_at
            )
            self.storage.save_concept(unit, profile_id=target_profile)
            concepts_created += 1

        for a_data in result_data.get("associations", []):
            if a_data.get("source_id") and a_data.get("target_id"):
                assoc = Association(
                    profile_id=target_profile,
                    source_id=a_data["source_id"],
                    target_id=a_data["target_id"],
                    relation=a_data.get("relation", "related_to"),
                    weight=float(a_data.get("weight", 0.6)),
                    context=a_data.get("context", "")
                )
                self.storage.add_association(assoc, profile_id=target_profile)
                associations_created += 1

        # Execute explicit LLM fusions if present
        llm_fusions_count = 0
        for fusion in result_data.get("fusions", []):
            primary_id = fusion.get("primary_id")
            dup_ids = fusion.get("duplicate_ids", [])
            if primary_id and dup_ids:
                fuse_res = self.storage.merge_concepts(primary_id, dup_ids, profile_id=target_profile)
                if fuse_res.get("status") == "merged":
                    llm_fusions_count += len(fuse_res.get("merged_ids", []))

        # Automatic Graph Healing: Detect duplicates and bridge disjointed memories
        auto_dedup = self.storage.detect_and_fuse_duplicates(profile_id=target_profile)
        auto_bridges = self.storage.bridge_disjointed_memories(profile_id=target_profile)
        total_merged = llm_fusions_count + auto_dedup.get("duplicates_merged", 0)
        bridged_count = auto_bridges.get("synaptic_bridges_formed", 0)

        # Mark episodes as consolidated
        episode_ids = [ep.id for ep in episodes if ep.id is not None]
        self.storage.mark_stm_consolidated(episode_ids)

        return {
            "status": "consolidated",
            "episodes_processed": len(episodes),
            "concepts_updated": concepts_created,
            "associations_formed": associations_created,
            "duplicates_merged": total_merged,
            "synaptic_bridges_formed": bridged_count,
            "details": f"Successfully consolidated {len(episodes)} episodes into {concepts_created} concept units ({total_merged} duplicates merged, {bridged_count} synaptic bridges formed)."
        }

    def start_async_sleep_cycle(self, profile_id: Optional[str] = None, max_episodes: int = 20) -> Dict[str, Any]:
        """
        Starts sleep consolidation asynchronously in a background thread and returns immediately.
        Her app stays responsive while the brain processes memories.
        """
        target_profile = (profile_id or self.storage.get_active_profile_id()).strip().lower()

        # Check if already running for this profile
        latest = self.storage.get_latest_sleep_task(profile_id=target_profile)
        if latest and latest.get("status") == "running":
            return {
                "status": "already_running",
                "task_id": latest["task_id"],
                "profile_id": target_profile,
                "message": f"Sleep consolidation for '{target_profile}' is already in progress (task_id: {latest['task_id']})."
            }

        task_id = f"sleep_{uuid.uuid4().hex[:8]}"
        self.storage.record_sleep_task_start(task_id, target_profile)

        def _worker():
            try:
                res = self.run_sleep_cycle(profile_id=target_profile, max_episodes=max_episodes)
                self.storage.record_sleep_task_finish(task_id, status="completed", result_dict=res)
            except Exception as e:
                logger.exception(f"Background sleep consolidation failed for task {task_id}")
                self.storage.record_sleep_task_finish(task_id, status="failed", error=str(e))

        thread = threading.Thread(target=_worker, daemon=True, name=f"SleepWorker-{task_id}")
        thread.start()

        return {
            "status": "sleeping",
            "task_id": task_id,
            "profile_id": target_profile,
            "message": f"Companion '{target_profile}' has fallen asleep. Memory consolidation is running in the background. Use 'check_sleep_status' to monitor progress."
        }

    def get_sleep_status(self, task_id: Optional[str] = None, profile_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Checks the status of background sleep consolidation.
        """
        target_profile = (profile_id or self.storage.get_active_profile_id()).strip().lower()
        if task_id:
            task = self.storage.get_sleep_task(task_id)
        else:
            task = self.storage.get_latest_sleep_task(target_profile)

        if not task:
            return {
                "status": "no_task_found",
                "profile_id": target_profile,
                "message": f"No sleep tasks found for profile '{target_profile}'."
            }

        return {
            "task_id": task["task_id"],
            "profile_id": task["profile_id"],
            "status": task["status"],
            "started_at": task["started_at"],
            "finished_at": task["finished_at"],
            "result": task["result"],
            "error": task["error"]
        }

    def _heuristic_fallback_consolidation(self, episodes: List[STMEpisode], profile_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Fallback consolidation rule engine if no brain is reachable.
        Ensures memories are never lost and sleep consolidation gracefully succeeds.
        Reuses existing concept IDs matching episode tags to prevent duplicate concepts.
        """
        target_profile = (profile_id or self.storage.get_active_profile_id()).strip().lower()
        existing_concepts = self.storage.get_all_concepts(profile_id=target_profile)
        tag_to_concept_id = {}
        for c in existing_concepts:
            tag_to_concept_id[c.id.lower()] = c.id
            tag_to_concept_id[c.name.lower().replace(" ", "_")] = c.id
            for t in c.tags:
                tag_to_concept_id[t.lower()] = c.id

        concepts = []
        associations = []

        for ep in episodes:
            primary_tag = ep.tags[0] if ep.tags else "general_memory"
            
            # Check if an existing concept already matches this tag or episode
            matched_id = None
            for t in ep.tags:
                if t.lower() in tag_to_concept_id:
                    matched_id = tag_to_concept_id[t.lower()]
                    break

            cid = matched_id or f"concept_{primary_tag.lower().replace(' ', '_')}"
            
            story = ep.immediate_opinion or ep.raw_content
            opinion = f"I remember when this happened: {ep.raw_content}"
            if ep.immediate_opinion:
                opinion += f" My thought at the time was: '{ep.immediate_opinion}'"

            concepts.append({
                "id": cid,
                "name": primary_tag.replace("_", " ").title(),
                "aliases": ep.tags[1:] if len(ep.tags) > 1 else [],
                "category": "event",
                "tags": ep.tags,
                "sensory_attributes": ep.sensory_context.model_dump(exclude_none=True),
                "opinion_and_story": opinion,
                "emotional_valence": ep.emotional_valence,
                "importance": 0.6
            })

            # Link tags together
            for i in range(len(ep.tags) - 1):
                t1 = tag_to_concept_id.get(ep.tags[i].lower(), f"concept_{ep.tags[i].lower().replace(' ', '_')}")
                t2 = tag_to_concept_id.get(ep.tags[i+1].lower(), f"concept_{ep.tags[i+1].lower().replace(' ', '_')}")
                if t1 != t2:
                    associations.append({
                        "source_id": t1,
                        "target_id": t2,
                        "relation": "co_occurred_in_memory",
                        "weight": 0.6,
                        "context": ep.raw_content[:60]
                    })

        return {"concepts": concepts, "associations": associations, "fusions": []}
