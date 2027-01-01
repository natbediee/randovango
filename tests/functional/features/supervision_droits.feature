# language: fr
Fonctionnalité: La supervision est réservée aux admins
  Les décisions de la supervision priment sur les agents et changent ce que voient les voyageurs :
  seul un compte admin peut les lire, les prendre ou les annuler.

  Plan du scénario: Sans jeton valide, aucune route ne répond
    Étant donné un visiteur avec un jeton <jeton>
    Quand il appelle <methode> <route>
    Alors la réponse est 401
    Et aucune décision n'est enregistrée

    Exemples:
      | jeton    | methode | route                          |
      | absent   | GET     | /api/supervision/reviews/spots |
      | invalide | GET     | /api/supervision/reviews/spots |
      | expiré   | GET     | /api/supervision/reviews/spots |
      | absent   | POST    | /api/supervision/decisions     |
      | absent   | GET     | /api/supervision/decisions     |
      | invalide | DELETE  | /api/supervision/decisions/1   |
      | absent   | GET     | /api/supervision/reviews/summary |
      | absent   | PUT     | /api/supervision/services/1    |
      | absent   | GET     | /api/supervision/agents/ratings |
      | absent   | GET     | /api/supervision/agents/cost   |
      | absent   | GET     | /api/supervision/agents/passages |

  Scénario: Le jeton n'est lu que dans le cookie de connexion
    Étant donné un admin qui envoie son jeton valide dans l'en-tête Authorization, sans cookie
    Quand il appelle GET /api/supervision/reviews/spots
    Alors la réponse est 401

  Scénario: Un voyageur sans compte est refusé, même avec un jeton valide
    Étant donné un voyageur sans compte, avec son jeton invité
    Quand il appelle GET /api/supervision/reviews/spots
    Alors la réponse est 403
    Et aucune décision n'est enregistrée

  Plan du scénario: Un compte qui n'est pas admin est refusé partout
    Étant donné un utilisateur connecté avec le rôle "<role>"
    Quand il appelle <methode> <route>
    Alors la réponse est 403
    Et aucune décision n'est enregistrée

    Exemples:
      | role        | methode | route                                   |
      | contributor | GET     | /api/supervision/reviews/spots          |
      | user        | GET     | /api/supervision/reviews/spots          |
      | contributor | POST    | /api/supervision/decisions              |
      | contributor | GET     | /api/supervision/decisions              |
      | user        | GET     | /api/supervision/decisions              |
      | contributor | PUT     | /api/supervision/decisions/1            |
      | contributor | DELETE  | /api/supervision/decisions/1            |
      | contributor | GET     | /api/supervision/reviews/services       |
      | contributor | POST    | /api/supervision/decisions/1/audit      |
      | contributor | GET     | /api/supervision/reviews/summary        |
      | contributor | GET     | /api/supervision/reviews/cities         |
      | user        | GET     | /api/supervision/reviews/cities         |
      | contributor | GET     | /api/supervision/agents/passages?ville=622 |
      | contributor | GET     | /api/supervision/search/services         |
      | contributor | GET     | /api/supervision/services/1              |
      | contributor | PUT     | /api/supervision/services/1              |
      | contributor | GET     | /api/supervision/search/spots            |
      | contributor | GET     | /api/supervision/search/pepites          |
      | contributor | GET     | /api/supervision/agents/ratings          |
      | user        | GET     | /api/supervision/agents/ratings          |
      | contributor | GET     | /api/supervision/agents/cost             |
      | user        | GET     | /api/supervision/agents/cost             |
      | user        | GET     | /api/supervision/agents/passages         |

  Scénario: Un admin enregistre une décision à son nom
    Étant donné un utilisateur connecté avec le rôle "admin"
    Quand il décide de "garder" le spot 574
    Alors la réponse est 200
    Et la décision "garder" sur le spot 574 est enregistrée au nom de l'utilisateur

  Scénario: Une décision inconnue est refusée
    Étant donné un utilisateur connecté avec le rôle "admin"
    Quand il décide de "supprimer" le spot 574
    Alors la réponse est 422
    Et aucune décision n'est enregistrée

  Scénario: Un rôle admin retiré vaut tout de suite, même avec un jeton encore valide
    Étant donné un utilisateur connecté avec le rôle "admin"
    Et son rôle admin vient de lui être retiré
    Quand il décide de "garder" le spot 574
    Alors la réponse est 403
    Et aucune décision n'est enregistrée
