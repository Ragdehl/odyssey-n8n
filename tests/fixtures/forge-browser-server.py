"""Serve the real Notes HTTP adapter and static Forge smoke page over one synthetic workspace."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from odyssey_core.context import ContextIndex
from odyssey_core.forge import ForgeDraftRepository
from odyssey_core.local_conversations import ConversationRootResolver
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.semantic import SemanticEntityIndex
from odyssey_core.storage import VaultRepository
from odyssey_runtime.composition import RuntimeComposition
from odyssey_runtime.forge import HefestoDesigner
from odyssey_runtime.insights import InsightsService
from odyssey_runtime.server import _handler_for

ROOT = Path(__file__).resolve().parents[2]


class SyntheticHefesto:
    """Return an explicit local response while preserving the UI's latest manual draft."""

    def respond(self, context: Mapping[str, object]) -> Mapping[str, object]:
        if context.get("task") == "translate_presentations":
            name = str(context.get("name", ""))
            short = str(context.get("short_meaning", ""))
            return {
                "es": {"name": name, "short_meaning": short},
                "ca": {"name": name, "short_meaning": short},
                "en": {"name": name, "short_meaning": short},
            }
        scope = context["scope"]
        # Hefesto receives the bounded current catalog, not the full draft document.
        # This fixture only needs that catalog to avoid suggesting an existing type.
        candidate = {"types": json.loads(json.dumps(context["note_schema"]["types"]))}
        if scope["kind"] == "create_property":
            text = "La propuesta Profession queda como propiedad opcional de Personne."
            explanation = (
                "El borrador ya contiene la edición manual y la definición breve y completa."
            )
            person = next(item for item in candidate["types"] if item["id"] == "person")
            if not any(item["id"] == "profession" for item in person["properties"]):
                person["properties"].append(
                    {
                        "id": "profession",
                        "name": "Profession",
                        "value_type": "string",
                        "required": False,
                        "filterable": True,
                        "description": "Métier exercé, uniquement lorsqu’il est connu.",
                        "presentation": {
                            "names": {"fr": "Profession"},
                            "short_description": "Métier exercé, uniquement lorsqu’il est connu.",
                        },
                    }
                )
        elif scope["kind"] == "create_type":
            is_piso = "Piso" in str(context.get("user_message", ""))
            if is_piso:
                type_id, name = "piso", "Piso"
                definition = "Logement individuel d’un immeuble, suivi pour comparer des visites et des annonces."
                brief = "Logement individuel suivi pour comparer annonces et visites."
                text = "J’interprète Piso comme un logement à visiter. Les propriétés suggérées permettront de filtrer par état et de comparer les prix au mètre carré."
                explanation = "Le contexte de visites et de comparaison indique ici un logement, pas un étage."
                property_suggestions = [
                    {
                        "id": "reference",
                        "name": "Annonce",
                        "meaning": "Repère fictif de l’annonce.",
                        "definition": "Repère permettant de distinguer les annonces comparées.",
                        "value_type": "string",
                        "format_label": "Texte",
                        "presentation": {
                            "names": {
                                "es": "Anuncio",
                                "ca": "Anunci",
                                "fr": "Annonce",
                                "en": "Listing",
                            },
                            "short_descriptions": {
                                "es": "Referencia de la oferta ficticia.",
                                "ca": "Referència de l’oferta fictícia.",
                                "fr": "Repère fictif de l’annonce.",
                                "en": "Fictional listing reference.",
                            },
                        },
                    },
                    {
                        "id": "prix",
                        "name": "Prix",
                        "meaning": "Prix demandé en euros.",
                        "definition": "Prix demandé pour le logement, en euros.",
                        "value_type": "integer",
                        "format_label": "Nombre entier",
                        "presentation": {
                            "names": {"es": "Precio", "ca": "Preu", "fr": "Prix", "en": "Price"},
                            "short_descriptions": {
                                "es": "Precio solicitado en euros.",
                                "ca": "Preu demanat en euros.",
                                "fr": "Prix demandé en euros.",
                                "en": "Asking price in euros.",
                            },
                        },
                    },
                    {
                        "id": "surface",
                        "name": "Surface",
                        "meaning": "Surface habitable en m².",
                        "definition": "Surface habitable en mètres carrés.",
                        "value_type": "integer",
                        "format_label": "Nombre entier",
                        "presentation": {
                            "names": {
                                "es": "Superficie",
                                "ca": "Superfície",
                                "fr": "Surface",
                                "en": "Area",
                            },
                            "short_descriptions": {
                                "es": "Superficie habitable en m².",
                                "ca": "Superfície habitable en m².",
                                "fr": "Surface habitable en m².",
                                "en": "Living area in m².",
                            },
                        },
                    },
                    {
                        "id": "etat",
                        "name": "État",
                        "meaning": "État de la démarche de visite.",
                        "definition": "État explicitement observé de la démarche de visite.",
                        "value_type": "string",
                        "format_label": "Texte",
                        "presentation": {
                            "names": {"es": "Estado", "ca": "Estat", "fr": "État", "en": "Status"},
                            "short_descriptions": {
                                "es": "Estado de la visita.",
                                "ca": "Estat de la visita.",
                                "fr": "État de la visite.",
                                "en": "Visit status.",
                            },
                        },
                    },
                ]
                visual_example = {
                    "question": "Comparer le prix demandé au mètre carré des annonces fictives.",
                    "table": {
                        "columns": [
                            {"property_id": "reference", "value_type": "string"},
                            {"property_id": "prix", "value_type": "integer"},
                            {"property_id": "surface", "value_type": "integer"},
                        ],
                        "rows": [
                            {"reference": "A", "prix": 180000, "surface": 60},
                            {"reference": "B", "prix": 210000, "surface": 75},
                            {"reference": "C", "prix": 225000, "surface": 65},
                            {"reference": "D", "prix": 195000, "surface": 70},
                        ],
                    },
                    "depends_on": ["reference", "prix", "surface"],
                }
                filter_examples = [
                    {
                        "property_id": "etat",
                        "filter": "État = visite prévue",
                        "purpose": "Exemple fictif : retrouver les logements dont la visite est prévue.",
                    }
                ]
                questions = ["Quelle annonce a le prix au mètre carré le plus bas ?"]
            else:
                type_id, name = "personnage", "Personnage"
                definition = "Rôle d’un personnage représenté dans une œuvre ou un récit. Une personne historique reste une Persona dans les faits biographiques."
                brief = "Rôle narratif représenté dans une œuvre ou un récit."
                text = "Je propose un type Personnage pour les rôles narratifs, en le distinguant de Persona. Voici des propriétés facultatives et des exemples d’usage fictifs."
                explanation = "Le chevauchement avec Persona se décide selon le référent et l’usage; le caractère historique seul ne suffit pas."
                property_suggestions = [
                    {
                        "id": "oeuvre_origine",
                        "name": "Œuvre d’origine",
                        "meaning": "Œuvre source lorsqu’elle est connue.",
                        "definition": "Œuvre narrative dans laquelle ce personnage est représenté.",
                        "value_type": "string",
                        "format_label": "Texte",
                        "presentation": {
                            "names": {
                                "es": "Obra de origen",
                                "ca": "Obra d’origen",
                                "fr": "Œuvre d’origine",
                                "en": "Source work",
                            },
                            "short_descriptions": {
                                "es": "Obra fuente si se conoce.",
                                "ca": "Obra font quan es coneix.",
                                "fr": "Œuvre source lorsqu’elle est connue.",
                                "en": "Source work when known.",
                            },
                        },
                    },
                    {
                        "id": "univers",
                        "name": "Univers",
                        "meaning": "Univers narratif associé, s’il est établi.",
                        "definition": "Univers explicitement associé au personnage représenté.",
                        "value_type": "string",
                        "format_label": "Texte",
                        "presentation": {
                            "names": {
                                "es": "Universo",
                                "ca": "Univers",
                                "fr": "Univers",
                                "en": "Universe",
                            },
                            "short_descriptions": {
                                "es": "Universo narrativo asociado si consta.",
                                "ca": "Univers narratiu associat si consta.",
                                "fr": "Univers narratif associé, s’il est établi.",
                                "en": "Associated narrative universe when known.",
                            },
                        },
                    },
                    {
                        "id": "auteur_createur",
                        "name": "Auteur ou créateur",
                        "meaning": "Créateur attribué, si pertinent.",
                        "definition": "Auteur ou créateur explicitement associé à l’œuvre ou au personnage.",
                        "value_type": "string",
                        "format_label": "Texte",
                        "presentation": {
                            "names": {
                                "es": "Autor o creador",
                                "ca": "Autor o creador",
                                "fr": "Auteur ou créateur",
                                "en": "Author or creator",
                            },
                            "short_descriptions": {
                                "es": "Creador atribuido si es pertinente.",
                                "ca": "Creador atribuït si és pertinent.",
                                "fr": "Créateur attribué, si pertinent.",
                                "en": "Attributed creator when relevant.",
                            },
                        },
                    },
                    {
                        "id": "espece",
                        "name": "Espèce",
                        "meaning": "Espèce si cette distinction est utile.",
                        "definition": "Espèce explicitement attribuée au personnage.",
                        "value_type": "string",
                        "format_label": "Texte",
                        "presentation": {
                            "names": {
                                "es": "Especie",
                                "ca": "Espècie",
                                "fr": "Espèce",
                                "en": "Species",
                            },
                            "short_descriptions": {
                                "es": "Especie si esta distinción resulta útil.",
                                "ca": "Espècie si és útil distingir-la.",
                                "fr": "Espèce si cette distinction est utile.",
                                "en": "Species when this distinction is useful.",
                            },
                        },
                    },
                ]
                visual_example = {
                    "question": "Combien de personnages fictifs par univers ?",
                    "table": {
                        "columns": [
                            {"property_id": "univers", "value_type": "string"},
                            {"property_id": "oeuvre_origine", "value_type": "string"},
                            {"property_id": "auteur_createur", "value_type": "string"},
                            {"property_id": "espece", "value_type": "string"},
                        ],
                        "rows": [
                            {
                                "univers": "Fantasy",
                                "oeuvre_origine": "Les Portes d’Ambre",
                                "auteur_createur": "Camille Renaud",
                                "espece": "Humaine",
                            },
                            {
                                "univers": "Fantasy",
                                "oeuvre_origine": "La Forêt bleue",
                                "auteur_createur": "Noé Martin",
                                "espece": "Renard",
                            },
                            {
                                "univers": "Historique fictif",
                                "oeuvre_origine": "Le Carnet de Sélène",
                                "auteur_createur": "Inès Laurent",
                                "espece": "Humaine",
                            },
                        ],
                    },
                    "depends_on": ["univers"],
                }
                filter_examples = [
                    {
                        "property_id": "univers",
                        "filter": "Univers = Fantasy",
                        "purpose": "Exemple fictif : filtrer les personnages d’un univers.",
                    }
                ]
                questions = [visual_example["question"]]
            if not any(item.get("id") == type_id for item in candidate.get("types", [])):
                candidate["types"].append(
                    {
                        "id": type_id,
                        "name": name,
                        "description": definition,
                        "semantic_definition": definition,
                        "presentation": {
                            "names": {"fr": name},
                            "short_descriptions": {"fr": brief},
                        },
                        "examples": [],
                        "properties": [],
                    }
                )
        else:
            text = "Personnage nombra el papel narrativo representado; una persona histórica sigue siendo Persona si se registran hechos biográficos."
            explanation = (
                "La definición distingue Personnage de Personne por el referente, no por el nombre."
            )
        locales = ("es", "ca", "fr", "en")
        empty_constraints = {
            "enum": None,
            "format": None,
            "minimum": None,
            "maximum": None,
            "target_types": None,
            "unique_items": None,
            "hierarchy": None,
        }

        def localized(presentation, fallback_name, fallback_meaning):
            names = presentation.get("names", {})
            meanings = presentation.get("short_descriptions", {})
            if presentation.get("short_description") and not meanings:
                meanings = {"fr": presentation["short_description"]}
            return {
                "names": {locale: names.get(locale, "") for locale in locales},
                "short_descriptions": {locale: meanings.get(locale, "") for locale in locales},
            }

        def property_proposal(field):
            presentation = localized(
                field.get("presentation", {}), field.get("name", ""), field.get("description", "")
            )
            constraints = {**empty_constraints, **field.get("constraints", {})}
            return {
                "id": field["id"],
                "name": field.get("name") or presentation["names"].get("fr") or field["id"],
                "meaning": presentation["short_descriptions"].get("fr") or field["description"],
                "definition": field["description"],
                "value_type": field["value_type"],
                "constraints": constraints,
                "format_label": "Nombre entier" if field["value_type"] == "integer" else "Texte",
                "presentation": presentation,
            }

        type_proposal = None
        property_proposals = []
        selected_property_ids = []
        if scope["kind"] == "create_type":
            type_presentation = localized(
                {"names": {"fr": name}, "short_descriptions": {"fr": brief}}, name, brief
            )
            type_proposal = {
                "id": type_id,
                "name": name,
                "meaning": brief,
                "definition": definition,
                "examples": [],
                "presentation": type_presentation,
            }
            property_proposals = [
                {
                    "id": item["id"],
                    "name": item["name"],
                    "meaning": item["meaning"],
                    "definition": item["definition"],
                    "value_type": item["value_type"],
                    "constraints": {**empty_constraints, **item.get("constraints", {})},
                    "format_label": item["format_label"],
                    "presentation": localized(item["presentation"], item["name"], item["meaning"]),
                }
                for item in property_suggestions
            ]
            selected_property_ids = [item["id"] for item in property_proposals]
            visual_columns = visual_example["table"]["columns"]
            visual_example = {
                "question": visual_example["question"],
                "columns": [
                    {
                        "property_id": column["property_id"],
                        "value_type": column["value_type"],
                        "constraints": column.get("constraints"),
                        "unit": column.get("unit"),
                    }
                    for column in visual_columns
                ],
                "rows": [
                    {"values": [row[column["property_id"]] for column in visual_columns]}
                    for row in visual_example["table"]["rows"]
                ],
                "depends_on": visual_example["depends_on"],
            }
            outcome = "change"
        elif scope["kind"] == "create_property":
            original_type = next(
                item
                for item in context["draft_document"]["types"]
                if item["id"] == scope["type_id"]
            )
            updated_type = next(
                item for item in candidate["types"] if item["id"] == scope["type_id"]
            )
            original_ids = {item["id"] for item in original_type["properties"]}
            added = [item for item in updated_type["properties"] if item["id"] not in original_ids]
            property_proposals = [property_proposal(item) for item in added]
            outcome = "change" if added else "reuse_existing"
            visual_example = None
            filter_examples, questions = [], []
        else:
            outcome = "no_change"
            visual_example = None
            filter_examples, questions = [], []

        result = {
            "assistant_text": text,
            "explanation": explanation,
            "outcome": outcome,
            "type_proposal": type_proposal,
            "property_proposals": property_proposals,
            "selected_property_ids": selected_property_ids,
            "filter_examples": filter_examples,
            "analytics_questions": questions,
            "visual_example": visual_example,
            "unresolved_decision": "",
        }
        return result


class SyntheticEmbedder:
    model_name = "tests/forge-http"
    model_version = "1"

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [[1.0, float(len(text) % 11)] for text in texts]

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return self.embed_documents(texts)


def build_runtime(state_root: Path) -> RuntimeComposition:
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    schema_path = state_root / "note-schema.json"
    schema_path.write_text(
        json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    vault_path = state_root / "vault"
    vault_path.mkdir(parents=True, exist_ok=True)
    repository = VaultRepository(vault_path)
    runtime_root = state_root / "indexes"
    runtime_root.mkdir(parents=True, exist_ok=True)
    context_path = runtime_root / "context.sqlite3"
    semantic_path = runtime_root / "semantic.sqlite3"
    embedder = SyntheticEmbedder()
    context_index = ContextIndex(context_path)
    semantic_index = SemanticEntityIndex(semantic_path)
    context_index.rebuild(repository, schema, embedder)
    semantic_index.rebuild(repository, schema, embedder)

    def publish_indexes(candidate: Mapping[str, object]) -> None:
        staging = Path(tempfile.mkdtemp(prefix="forge-index-", dir=runtime_root))
        try:
            staged_context = staging / "context.sqlite3"
            staged_semantic = staging / "semantic.sqlite3"
            ContextIndex(staged_context).rebuild(repository, dict(candidate), embedder)
            SemanticEntityIndex(staged_semantic).rebuild(repository, dict(candidate), embedder)
            os.replace(staged_context, context_path)
            os.replace(staged_semantic, semantic_path)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def synthetic_iris(question, _atlas_result, evidence, _schema, _clock, column_semantics):
        if not evidence or evidence[0].get("sql") != "SELECT * FROM forge_example":
            raise AssertionError("Iris fixture received no executed synthetic SQL evidence")
        columns = evidence[0].get("columns", [])
        if len(column_semantics) != len(columns):
            raise AssertionError("Iris fixture received incomplete property semantics")
        for index, metadata in enumerate(column_semantics):
            if metadata.get("sql_alias") != f"c_{index}" or not metadata.get("property_id"):
                raise AssertionError("Iris fixture received incorrect property-to-column mapping")
        if "prix" in question.lower() and not any(
            item.get("unit") == "€" for item in column_semantics
        ):
            raise AssertionError("Apartment price did not carry its declared euro unit")
        if "prix" in question.lower() and not any(
            item.get("unit") == "m²" for item in column_semantics
        ):
            raise AssertionError("Apartment area did not carry its declared square-meter unit")
        if len(columns) == 3:
            sql = "SELECT c_0, ROUND(c_1 * 1.0 / c_2, 2) AS price_per_area FROM forge_example ORDER BY c_0"
            chart = {
                "type": "bar",
                "title": question,
                "x_column": "c_0",
                "value_column": "price_per_area",
                "series_column": None,
                "x_label": "Annonce",
                "value_label": "Prix / m²",
                "unit": "€",
            }
        else:
            sql = "SELECT c_0, COUNT(*) AS character_count FROM forge_example GROUP BY c_0 ORDER BY c_0"
            chart = {
                "type": "bar",
                "title": question,
                "x_column": "c_0",
                "value_column": "character_count",
                "series_column": None,
                "x_label": "Univers",
                "value_label": "Personnages fictifs",
                "unit": "",
            }
        return {
            "status": "ready",
            "explanation": "Graphique Iris issu de SQL exécuté sur des lignes fictives temporaires.",
            "sql": sql,
            "chart": chart,
        }

    insights = InsightsService(
        context_index=context_index,
        root_resolver=ConversationRootResolver(state_root / "conversations"),
        atlas_reader=lambda *_args: (_ for _ in ()).throw(
            AssertionError("normal Atlas is not used by Forge preview")
        ),
        iris_interpreter=synthetic_iris,
        clock=lambda: {"date": "2026-12-12", "time": "12:00:00", "timezone": "Europe/Paris"},
    )

    return RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=NotesQueryService(repository, schema, context_index),
        canonical_schema=schema,
        forge_repository=ForgeDraftRepository(state_root / "forge-drafts.sqlite3"),
        hefesto_designer=HefestoDesigner(synthetic=SyntheticHefesto().respond),
        insights_service=insights,
        canonical_schema_path=schema_path,
        publish_schema_indexes=publish_indexes,
        queue_workspace="synthetic-workspace",
    )


def serve_static(handler, request_path: str) -> bool:
    relative = urlsplit(request_path).path.lstrip("/")
    if relative == "":
        relative = "tests/fixtures/forge-browser-smoke.html"
    if not (
        relative.startswith("tests/fixtures/forge-browser-smoke.")
        or relative.startswith("odyssey_web/")
    ):
        return False
    target = (ROOT / relative).resolve()
    try:
        target.relative_to(ROOT)
        body = target.read_bytes()
    except (OSError, ValueError):
        return False
    content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    handler.send_response(HTTPStatus.OK)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    args.state_dir.mkdir(parents=True, exist_ok=True)
    runtime = build_runtime(args.state_dir)
    runtime_handler = _handler_for(runtime)

    class ForgeSmokeHandler(runtime_handler):
        def do_GET(self) -> None:
            if self.path == "/healthz":
                super().do_GET()
            elif not serve_static(self, self.path):
                self.send_error(HTTPStatus.NOT_FOUND)

    with ThreadingHTTPServer((args.host, args.port), ForgeSmokeHandler) as server:
        print(f"Forge synthetic runtime listening on http://{args.host}:{args.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
