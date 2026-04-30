"""多语言支持 — locale 配置集中管理。

提供 locale → 语言名称的映射，供引擎层（subagent_skill）和示例层（api）共用。
新增语言只需在此处添加一行，无需修改业务代码。
"""

from __future__ import annotations

__all__ = ["LOCALE_MAP", "get_lang_name"]

LOCALE_MAP: dict[str, dict[str, str]] = {
    "zh-CN": {"name": "简体中文", "label": "中文"},
    "zh-TW": {"name": "繁體中文", "label": "繁體中文"},
    "en-US": {"name": "English", "label": "English"},
    "ja-JP": {"name": "日本語", "label": "日本語"},
    "ko-KR": {"name": "한국어", "label": "한국어"},
    "de-DE": {"name": "Deutsch", "label": "Deutsch"},
    "fr-FR": {"name": "Français", "label": "Français"},
    "es-ES": {"name": "Español", "label": "Español"},
    "pt-BR": {"name": "Português", "label": "Português"},
    "ru-RU": {"name": "Русский", "label": "Русский"},
    "ar-SA": {"name": "العربية", "label": "العربية"},
    "th-TH": {"name": "ไทย", "label": "ไทย"},
    "vi-VN": {"name": "Tiếng Việt", "label": "Tiếng Việt"},
    "id-ID": {"name": "Bahasa Indonesia", "label": "Indonesia"},
    "ms-MY": {"name": "Bahasa Melayu", "label": "Melayu"},
    "it-IT": {"name": "Italiano", "label": "Italiano"},
    "nl-NL": {"name": "Nederlands", "label": "Nederlands"},
    "pl-PL": {"name": "Polski", "label": "Polski"},
    "tr-TR": {"name": "Türkçe", "label": "Türkçe"},
    "hi-IN": {"name": "हिन्दी", "label": "हिन्दी"},
}


def get_lang_name(locale: str) -> str:
    """获取 locale 对应的语言名称，未知 locale 原样返回。"""
    entry = LOCALE_MAP.get(locale)
    return entry["name"] if entry else locale
