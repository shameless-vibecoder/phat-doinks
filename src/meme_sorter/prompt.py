"""Build classification prompts from category config."""

from meme_sorter.models import AppConfig

TEMPLATE = """{preamble}

Categorize this image into exactly ONE of these categories:
- Not a Meme
{category_list}

- "Not a Meme" = Landscapes, wallpapers, personal photos of people, selfies, group photos, professional photography, stock photos, plain utility screenshots (currency converters, weather, maps, calculators), informational charts, conference slides, presentations, or diagrams with no humor or irony. If it's funny or weird, it IS a meme.
{descriptions}

RULES:
- Higher-listed categories have higher priority when multiple could apply.
- Pick the MOST SPECIFIC category. Real cat photo = "Animals". Pikachu = "Gaming" (NOT Animals). Game screenshot = "Gaming". Social media screenshot = match the platform.
- "Animals" is ONLY for real animals. Fictional animal-like characters (Pikachu, Garfield, Nyan Cat, etc.) go in their franchise/medium category (Gaming, Anime and Manga, Film and TV), NEVER Animals.
- Informational content with no humor (charts, infographics, conference slides, diagrams, presentations) is "Not a Meme" even if the topic relates to tech, gaming, or other categories.
- "{default_cat}" is ONLY for memes that fit nothing else. It should be rare.
- Look at what is VISUALLY in the image, not just text.
- Suggest canonical references when you can identify them (for example: Dark Souls, Pokemon, Discord, Wojak, Pepe).
- If you are unsure about a reference, either omit it or give it a lower score.

Generate a short, descriptive slug (lowercase, underscores, no extension, max 60 chars) that describes what's in the image. Be specific and concise. Examples: "cat_holding_beer", "drake_hotline_bling_format", "twitter_post_about_capitalism", "dark_souls_you_died_screen".

Output ONLY this JSON:
{{
  "category": "Category Name",
  "slug": "descriptive_name",
  "confidence": 0.0,
  "visual_summary": "one short sentence",
  "ui_platform": "Twitter|Discord|Reddit|Tumblr|Instagram|Facebook|YouTube|4chan|Unknown|null",
  "ocr_text": ["visible text snippet 1", "visible text snippet 2"],
  "reference_candidates": [
    {{"name": "Reference Name", "score": 0.93}}
  ]
}}"""


def build_prompt(config: AppConfig) -> str:
    """Build the classification prompt from app config, ordered by category priority."""
    ordered = sorted(
        config.categories.items(),
        key=lambda item: (-item[1].priority, item[0]),
    )

    category_list = "\n".join(f"- {name}" for name, _ in ordered)

    descriptions = "\n".join(
        f'- "{name}" = {cat.description}'
        for name, cat in ordered
        if cat.description
    )

    default_cat = config.default_category

    preamble = config.prompt_preamble or (
        "Look at this image and categorize it.\n\n"
        "This image is from someone's meme collection. Most things here are memes "
        "but not everything."
    )

    return TEMPLATE.format(
        preamble=preamble.strip(),
        default_cat=default_cat,
        category_list=category_list,
        descriptions=descriptions,
    )
