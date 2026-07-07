"""CI Scientists Live — backend package (event capture, transcription, ship).

Holds the transcription-engine catalog (``engines``), the audio-engine registry
(``transcription`` — Phase 2), the post-call structuring stages (``structuring``
— Phase 2) and the ship bridge (``ship`` — Phase 2). Audio transcription NEVER
routes through ``app/llm.py`` (different SDK shape; 18 §8).
"""
