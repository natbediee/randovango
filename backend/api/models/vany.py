"""
Modèles Pydantic des routes de Vany (issue #23) : ce que le navigateur envoie pour débloquer Vany,
et ce qu'un admin envoie pour créer un code.
"""
from pydantic import BaseModel, Field


class VanyCodeRedeem(BaseModel):
    """Le code contributeur saisi par le voyageur sur la page de déblocage."""
    code: str = Field(..., max_length=40, description="Le code, par exemple VANY-AB12-CD34 (majuscules ou minuscules)")


class VanyCodeCreate(BaseModel):
    """Le contributeur à qui l'admin donne un nouveau code."""
    owner_username: str = Field(..., max_length=80, description="Le nom du compte contributeur")
