"""invoice-intel: three-way invoice matching and duplicate detection with citations."""

from .duplicates import DuplicateConfig, find_duplicates
from .extract import extract_directory, make_extractor
from .generator import GenConfig, generate
from .llm import LLMConfig, LLMExtractor
from .matching import MatchConfig, three_way_match
from .models import Citation, ExtractedDoc, Flag, verify_citation
from .parser import parse_document
from .pipeline import Report, analyze, analyze_directory

__all__ = [
    "Citation",
    "DuplicateConfig",
    "ExtractedDoc",
    "Flag",
    "GenConfig",
    "LLMConfig",
    "LLMExtractor",
    "MatchConfig",
    "Report",
    "analyze",
    "analyze_directory",
    "extract_directory",
    "find_duplicates",
    "generate",
    "make_extractor",
    "parse_document",
    "three_way_match",
    "verify_citation",
]
__version__ = "0.1.0"
