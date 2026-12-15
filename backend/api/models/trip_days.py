"""
Les corps des routes qui écrivent un jour du voyage (étapes 1 à 4, pépites), vérifiés par Pydantic (issue #190).

Avant, ces routes recevaient un dict quelconque (data: dict = Body(...)) : un champ mal nommé ou d'un mauvais type
arrivait jusqu'à la base. Le modèle refuse maintenant le corps (422) avec un message qui nomme le champ, et /docs
montre ce que chaque route attend.

Le numéro du jour est un entier strict : « 2 » en texte, 2.5 ou true sont refusés, comme le faisait déjà
trip_limits.check_day_in_trip. Que le jour soit bien dans le séjour, c'est toujours check_day_in_trip qui le vérifie :
la durée est en base, pas dans le corps.
"""
from pydantic import BaseModel, Field, StrictInt


class DayChoice(BaseModel):
    """
    Le choix d'un jour aux étapes 2, 3 et 4 (PUT /update_plan/{plan_id}). Chaque étape n'envoie que son choix :
    {"hike_id": 12, "day_number": 2} à l'étape 2, {"spot_id": 3, ...} à l'étape 3, {"services": [8, 9], ...} à l'étape 4.
    hike_id ou spot_id à null : « sans rando » ou « autre hébergement ». Un champ absent laisse la colonne telle quelle :
    la route ne passe au service que les champs envoyés (model_dump(exclude_unset=True)).
    """
    model_config = {"json_schema_extra": {"examples": [{"hike_id": 12, "day_number": 1}]}}

    day_number: StrictInt = 1
    hike_id: StrictInt | None = None
    spot_id: StrictInt | None = None
    services: list[StrictInt] | None = None


class DayCity(BaseModel):
    """La ville d'un jour du voyage (PUT /step1/update_day_city/{plan_id}) : {"day_number": 2, "city_id": 5}."""
    day_number: StrictInt
    city_id: StrictInt


class DaySeen(BaseModel):
    """Le voyageur a vu les idées d'un jour (PUT /pepites/seen/{plan_id}) : {"day_number": 2}."""
    day_number: StrictInt = 1


class PepiteChoice(BaseModel):
    """
    Ajouter une idée à un jour du voyage, ou l'en retirer (PUT /pepites/choose/{plan_id}) :
    {"day_number": 2, "pepite_id": 15, "added": true} ; "added": false la retire.
    """
    day_number: StrictInt = 1
    pepite_id: StrictInt = Field(ge=1)
    added: bool = True
