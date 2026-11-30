from __future__ import annotations
from typing import List, Dict, Any, Optional
from datetime import datetime
from pydantic import BaseModel, Field

class CharacterProfile(BaseModel):
    """Character/companion profile for memory isolation."""
    id: str = Field(..., description="Unique profile slug, e.g. 'luna' or 'atlas'")
    name: str = Field(..., description="Display name for the character")
    description: Optional[str] = Field(default=None, description="Character description or persona notes")
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())

class ImageRef(BaseModel):
    """Reference to an image associated with a memory unit or short-term episode."""
    path_or_url: str = Field(..., description="Local filepath or URL to image")
    caption: Optional[str] = Field(default=None, description="Visual description or context of what was seen")
    captured_at: Optional[str] = Field(default=None, description="When image was recorded")
    visual_tags: List[str] = Field(default_factory=list, description="Visual tags e.g. ['furry', 'black', 'fangs']")

class SensoryAttributes(BaseModel):
    """Sensory perceptions tied to the concept memory."""
    visual: Optional[str] = Field(default=None, description="Visual look, color, shape, size")
    auditory: Optional[str] = Field(default=None, description="Sound, bark, voice, tone, loudness")
    olfactory: Optional[str] = Field(default=None, description="Smell, scent, e.g. 'sweet rose', 'smells bad/rotten'")
    tactile: Optional[str] = Field(default=None, description="Texture, feel, touch, e.g. 'rough fur', 'silky petal'")
    temperature: Optional[str] = Field(default=None, description="Thermal feel, e.g. 'burning hot breath', 'icy cold'")
    custom: Dict[str, Any] = Field(default_factory=dict, description="Additional arbitrary perceptual traits")

class MemoryUnit(BaseModel):
    """
    A Long-Term Memory Concept Unit in the brain's associative network.
    Scoped by character profile.
    """
    id: str = Field(..., description="Unique concept slug, e.g., 'dog_neighbor_black' or 'flower_blue_stinky'")
    profile_id: Optional[str] = Field(default=None, description="Character profile this memory belongs to")
    name: str = Field(..., description="Human-readable concept name")
    aliases: List[str] = Field(default_factory=list, description="Alternative names or slang for this concept")
    category: str = Field(default="entity", description="Category: entity, location, animal, plant, feeling, abstract")
    tags: List[str] = Field(default_factory=list, description="Searchable tags, e.g. ['dog', 'black', 'fierce', 'neighbor']")
    sensory_attributes: SensoryAttributes = Field(default_factory=SensoryAttributes)
    
    # LLM's direct opinion and narrative story in its own words
    opinion_and_story: str = Field(
        default="", 
        description="The companion's personal opinion, reflection, and narrative/story in its own first-person voice"
    )
    
    # Images saved with memories
    images: List[ImageRef] = Field(
        default_factory=list, 
        description="Images linked to this memory concept"
    )
    
    emotional_valence: float = Field(
        default=0.0, 
        ge=-1.0, 
        le=1.0, 
        description="Emotional rating: -1.0 (fear/threat) to +1.0 (love/joy/comfort)"
    )
    importance: float = Field(
        default=0.5, 
        ge=0.0, 
        le=1.0, 
        description="Memory salience (0.0 to 1.0). Flashbulb/crucial memories have higher importance"
    )
    
    access_count: int = Field(default=0, description="Hebbian retrieval count (frequently recalled memories strengthen)")
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    last_accessed_at: str = Field(default_factory=lambda: datetime.now().isoformat())

class Association(BaseModel):
    """
    A Synaptic link between two concept memory units.
    Scoped by character profile.
    """
    profile_id: Optional[str] = Field(default=None, description="Character profile this association belongs to")
    source_id: str = Field(..., description="Origin concept ID")
    target_id: str = Field(..., description="Destination concept ID")
    relation: str = Field(..., description="Relationship type (e.g. 'instance_of', 'located_near', 'smells_like', 'causes')")
    weight: float = Field(default=0.5, ge=0.0, le=1.0, description="Synaptic strength between concepts")
    bidirectional: bool = Field(default=True, description="Whether relation applies in reverse")
    context: Optional[str] = Field(default=None, description="Why these two concepts are linked")
    last_reinforced_at: str = Field(default_factory=lambda: datetime.now().isoformat())

class STMEpisode(BaseModel):
    """
    High-detail short-term episodic memory.
    Stored sequentially in the hippocampal buffer before sleep consolidation.
    Scoped by character profile.
    """
    id: Optional[int] = None
    profile_id: Optional[str] = Field(default=None, description="Character profile this episode belongs to")
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat())
    raw_content: str = Field(..., description="Raw interaction, conversation, or episodic observation")
    sensory_context: SensoryAttributes = Field(default_factory=SensoryAttributes)
    images: List[ImageRef] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    immediate_opinion: Optional[str] = Field(default=None, description="Initial visceral reaction or thought")
    emotional_valence: float = Field(default=0.0, ge=-1.0, le=1.0)
    consolidated: bool = Field(default=False, description="Flagged true once processed during sleep")

class PerceivedMemoryUnit(BaseModel):
    """
    Formatted Memory Unit returned to the LLM.
    Implements human-like fuzzy time decay.
    """
    id: str
    profile_id: str = "default"
    name: str
    aliases: List[str]
    category: str
    tags: List[str]
    sensory_attributes: SensoryAttributes
    opinion_and_story: str
    images: List[ImageRef]
    emotional_valence: float
    importance: float
    connected_concepts_summary: List[str] = Field(default_factory=list)
    
    # Human-like perception metadata
    perceived_time: str = Field(..., description="Fuzzy human-like time perception, e.g. 'a few hours ago' or 'a long time ago'")
    fuzziness: str = Field(..., description="Perception clarity: 'vivid_recent', 'clear', 'softened', 'distant', or 'vague_echo'")

class STMSummaryContext(BaseModel):
    """
    Compact, high-density short-term memory startup context for the LLM.
    Designed to be retrieved instantly at the start of each chat session with minimal tokens.
    Includes the character's recent activity and brain fatigue / sleep necessity.
    """
    character_id: str
    character_name: str
    what_character_was_doing: str = Field(..., description="What the companion was recently up to or engaged in")
    recent_activity_summary: List[str] = Field(default_factory=list, description="Recent short-term events in chronological order")
    last_active_time: str = Field(..., description="Fuzzy recency of last interaction or activity")
    current_mood: str = Field(default="neutral", description="Companion's recent emotional state and thoughts")
    unconsolidated_episode_count: int = Field(default=0, description="Total active STM memories waiting to be consolidated")
    fatigue_score: float = Field(default=0.0, ge=0.0, le=1.0, description="Mental fatigue/sleepiness score (0.0=fresh, 1.0=exhausted)")
    sleep_urgency: str = Field(default="alert", description="Perceived urgency: 'alert', 'pleasant_drowsiness', 'tired', 'exhausted_needs_sleep'")
    sleep_urge_cue: str = Field(..., description="First-person feeling regarding tiredness and desire to sleep")
    concise_context_block: str = Field(..., description="Ready-to-inject micro context block for the LLM prompt")
