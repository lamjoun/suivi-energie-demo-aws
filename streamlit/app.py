"""Page de la démo AWS, lancée sur le poste : streamlit run streamlit/app.py

Elle crée la démo, affiche ses données, puis la supprime.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import asdict

import boto3
import streamlit as st
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

import verification
from client import ClientLambda, ErreurAppel
from codebuild import LIEN_CONNEXIONS, NOM as NOM_DEMO, ChaineCodeBuild, ErreurCodeBuild
from deploiement import (
    CONFIRMATION,
    CREER,
    INCONNUE,
    SUPPRIMER,
    Deploiement,
    ErreurGitHub,
    Execution,
    choisir_voyant,
    etat_aws,
    voyant_pendant_la_creation,
)
from socle import (
    ABSENT,
    PARTIEL,
    PERDU,
    PRESENT,
    TITRE_CREATION,
    ErreurSocle,
    Operation,
    codebuild_dans_le_socle,
    email_connu,
    etat_socle,
)

FONCTION = os.environ.get("FONCTION_API", "suivi-energie-demo-api")
REGION = os.environ.get("AWS_REGION", "eu-west-3")


FONCTIONS = [FONCTION, "suivi-energie-demo-integration"]
PASTILLES = {
    "vert": "🟢",
    "bleu": "🔵",  # en ligne, mais pas encore vérifiée
    "orange": "🟠",
    "rouge": "🔴",
    "gris": "⚪",
}
ETAPES = {"ok": "✅", "echec": "❌", "en_cours": "⏳", "a_venir": "▫️"}


SOCLES = {
    ABSENT: "Socle : absent. Créer le construira d'abord, depuis ce PC.",
    PARTIEL: "Socle : incomplet. Créer le complétera, ou supprime-le.",
    PERDU: "Socle : présent sur AWS, mais son état n'est pas sur ce PC. "
    "La page ne peut pas le supprimer.",
}


def nouvelle_session() -> boto3.Session:
    # Une session neuve relit la connexion faite avec « aws login ».
    return boto3.Session(region_name=REGION)


@st.cache_resource
def client_lambda():
    return nouvelle_session().client(
        "lambda",
        # Plus long que la limite de la fonction, et sans second appel caché.
        config=Config(read_timeout=70, retries={"total_max_attempts": 1}),
    )


def client_api() -> ClientLambda:
    return ClientLambda(client_lambda(), FONCTION)


GITHUB, CODEBUILD = "GitHub Actions", "CodeBuild"
ERREURS_CHAINE = (ErreurGitHub, ErreurCodeBuild)


@st.cache_resource
def chaine_github() -> Deploiement:
    return Deploiement()


@st.cache_resource
def chaine_codebuild() -> ChaineCodeBuild:
    return ChaineCodeBuild(
        lambda: nouvelle_session().client("codebuild"),
        connexions=lambda: nouvelle_session().client("codeconnections"),
    )


@st.cache_resource
def choix_retenu() -> dict[str, str]:
    """Le choix de chaîne doit survivre au rechargement de la page.

    `st.session_state` est vidé dès qu'on recharge. Sans ce relais, la page
    revenait silencieusement à GitHub Actions : le clic suivant lançait alors
    une chaîne que l'on ne croyait pas avoir choisie, et le compte rendu
    attribuait à l'une le travail de l'autre. Cas vécu, pas théorique.
    """
    return {"chaine": GITHUB}


def chaine_choisie() -> str:
    return st.session_state.get("chaine") or choix_retenu()["chaine"]


def retenir_le_choix() -> None:
    choix_retenu()["chaine"] = st.session_state["chaine"]


def deploiement():
    """La chaîne qui agit : les deux savent créer, tester et supprimer."""
    return chaine_github() if chaine_choisie() == GITHUB else chaine_codebuild()


@st.cache_resource
def operations() -> dict[str, Operation]:
    """Une opération par chaîne : chacune garde son propre avancement."""
    return {}


def operation() -> Operation:
    nom = chaine_choisie()
    if nom not in operations():
        operations()[nom] = Operation(deploiement(), nouvelle_session, FONCTIONS)
    return operations()[nom]


@st.cache_data(ttl=30, show_spinner="Lecture de GitHub…")
def _derniere_brute(finies: int, ou: str) -> dict | None:
    """Le cache ne garde que des types simples.

    Streamlit enregistre sur disque ce qu'il met en cache. Y ranger un objet
    d'une de nos classes casse dès qu'il recharge nos modules : la classe
    gardée n'est plus la même que la classe courante, et la page s'arrête sur
    une erreur incompréhensible. Un dictionnaire, lui, survit à tout.
    """
    derniere = deploiement().derniere()
    return asdict(derniere) if derniere else None


def lire_derniere(finies: int) -> Execution | None:
    # La chaîne choisie fait partie de la clé : les deux ont leurs exécutions.
    brute = _derniere_brute(finies, chaine_choisie())
    return Execution(**brute) if brute else None


@st.cache_data(ttl=30, show_spinner="Lecture d'AWS…")
def lire_etat_aws(finies: int) -> str:
    return etat_aws(client_lambda(), FONCTIONS)


@st.cache_data(ttl=30, show_spinner="Lecture du socle…")
def lire_etat_socle(finies: int) -> str:
    return etat_socle(nouvelle_session())


def tout_relire() -> None:
    for cache in (lire, _derniere_brute, lire_etat_aws, lire_etat_socle):
        cache.clear()


def erreur_aws(erreur: Exception) -> None:
    client_lambda.clear()  # le prochain essai relira la connexion
    st.error(
        "Appel AWS impossible. Si ta connexion a expiré, tape `aws login` "
        f"dans PowerShell, puis clique sur Actualiser. ({erreur})"
    )


@st.cache_data(ttl=60, show_spinner="Interrogation d'AWS…")
def lire(chemin: str, parametres: dict[str, str]) -> dict:
    return client_api().lire(chemin, **parametres)


def afficher_bilans() -> None:
    mois_disponibles = lire("/mois", {})["mois"]
    if not mois_disponibles:
        st.info("Aucun mois intégré. Dépose un fichier CSV dans S3.")
        return
    mois = st.selectbox(
        "Mois", mois_disponibles, index=len(mois_disponibles) - 1
    )
    bilans = lire("/bilans", {"mois": mois})["bilans"]
    total, depasses = st.columns(2)
    total.metric(
        "Consommation totale",
        f"{sum(b['conso_totale_kwh'] for b in bilans):.1f} kWh",
    )
    depasses.metric(
        "Sites au-dessus de l'objectif",
        f"{sum(b['objectif_depasse'] for b in bilans)} sur {len(bilans)}",
    )
    st.dataframe(bilans, hide_index=True)


def afficher_questions() -> None:
    questions = {q["numero"]: q for q in lire("/questions", {})["questions"]}
    numero = st.selectbox(
        "Question",
        list(questions),
        format_func=lambda n: f"{n}. {questions[n]['titre']}",
    )
    with st.form(f"question-{numero}"):
        saisies = {
            p["nom"]: st.text_input(
                p["description"],
                value=p["exemple"] if p["obligatoire"] else "",
                placeholder=p["exemple"],
                key=f"{numero}-{p['nom']}",
            ).strip()
            for p in questions[numero]["parametres"]
        }
        envoyer = st.form_submit_button("Répondre")
    if envoyer:
        parametres = {nom: v for nom, v in saisies.items() if v}
        resultat = lire(f"/questions/{numero}", parametres)["resultat"]
        lignes = resultat if isinstance(resultat, list) else [resultat]
        # Gardée : la page se relit souvent toute seule, et une réponse
        # affichée dans la foulée disparaîtrait au premier rafraîchissement.
        st.session_state["derniere_reponse"] = (numero, parametres, lignes)

    gardee = st.session_state.get("derniere_reponse")
    if not gardee or gardee[0] != numero:
        return
    _, parametres, lignes = gardee
    rappel = ", ".join(f"{nom} = {valeur}" for nom, valeur in parametres.items())
    st.caption(f"Réponse à la question {numero}" + (f" — {rappel}" if rappel else ""))
    if lignes:
        st.dataframe(lignes, hide_index=True)
    else:
        st.info("Aucun site concerné.")


st.set_page_config(page_title="Suivi énergie sur AWS", page_icon="⚡")
st.title("Suivi énergie sur AWS")
st.caption(f"Appel direct de la fonction {FONCTION}, région {REGION}")
if st.button("Actualiser"):
    tout_relire()


def afficher_execution() -> None:
    """L'exécution en cours sur la chaîne choisie, s'il y en a une."""
    ou = chaine_choisie()
    derniere = deploiement().derniere()
    if fichier := deploiement().en_attente():
        titre = "Création et tests" if fichier == CREER else "Suppression"
        st.warning(f"{titre} : demande envoyée, {ou} démarre.", icon="🟠")
    elif derniere and not derniere.terminee:
        titre = "Création et tests" if derniere.fichier == CREER else "Suppression"
        st.warning(f"{titre} en cours depuis {derniere.duree()}.", icon="🟠")
        for etat, nom in deploiement().etapes(derniere.numero):
            st.markdown(f"{ETAPES[etat]} {nom}")
        st.link_button(f"Voir le détail sur {ou}", derniere.url)


def occupee() -> bool:
    derniere = deploiement().derniere()
    return bool(
        operation().en_cours()
        or deploiement().en_attente()
        or (derniere and not derniere.terminee)
    )


@st.fragment(run_every=5)
def suivre() -> None:
    """Se relit seule pendant une opération."""
    try:
        if not occupee():
            tout_relire()
            st.rerun()
        if operation().en_cours():
            st.warning(
                f"{operation().titre} en cours. Laisse cette page et sa fenêtre "
                "PowerShell ouvertes.",
                icon="🟠",
            )
            for etat, nom in list(operation().etapes):
                st.markdown(f"{ETAPES[etat]} {nom}")
            if pause := operation().pause:
                st.error(pause, icon="⏸️")
        afficher_execution()
    except ERREURS_CHAINE as erreur:
        st.error(str(erreur))


def lancer(action: Callable[[], None]) -> None:
    if not operation().en_cours():
        operation().erreur = None  # une nouvelle demande efface l'ancien échec
    try:
        action()
    except (*ERREURS_CHAINE, ErreurSocle) as erreur:
        st.error(str(erreur))
    else:
        tout_relire()
        st.rerun()


def demander_suppression(saisie: str, avec_socle: bool, application: bool) -> None:
    if saisie != CONFIRMATION:
        raise ErreurSocle(
            f"Écris {CONFIRMATION} en majuscules. Rien n'a été supprimé."
        )
    if avec_socle:
        operation().supprimer(saisie)
    elif application:
        deploiement().lancer(SUPPRIMER, saisie)
    else:
        raise ErreurSocle(
            "L'application est déjà supprimée. Coche la case pour supprimer "
            "aussi le socle."
        )


def choisir_la_chaine() -> None:
    """Les deux chaînes lancent le même script : on choisit laquelle agit."""
    # Repartir du choix retenu, et non du défaut, après un rechargement.
    st.session_state.setdefault("chaine", choix_retenu()["chaine"])
    st.radio(
        "Déployer avec",
        (GITHUB, CODEBUILD),
        key="chaine",
        on_change=retenir_le_choix,
        horizontal=True,
        help="GitHub Actions reçoit un accès temporaire sans clé. CodeBuild "
        "tourne dans le compte AWS, avec un rôle de service, et lit le dépôt "
        "par une connexion à autoriser une fois dans la console.",
        disabled=operation().en_cours(),
    )
    if chaine_choisie() != CODEBUILD:
        return
    if not codebuild_dans_le_socle():
        st.warning(
            "CodeBuild n'est pas encore dans le socle. Clique sur Créer : il "
            "sera ajouté, puis sa connexion sera à autoriser une fois dans la "
            "console AWS.",
            icon="🟠",
        )
    elif chaine_codebuild().connexion_a_autoriser():
        # Le seul geste manuel de toute la démo : on le dit avant le clic.
        st.warning(
            "La connexion de CodeBuild à GitHub attend ton accord. Dans la "
            "console AWS : **CodePipeline → Paramètres → Connexions** → "
            f"**{NOM_DEMO}** → « Mettre à jour la connexion en attente ». "
            "Tant que ce n'est pas fait, CodeBuild ne peut pas lire le dépôt.",
            icon="🟠",
        )
        st.link_button("Ouvrir les connexions dans la console AWS", LIEN_CONNEXIONS)


def afficher_verification() -> None:
    """Le contrôle final : AWS est interrogé service par service."""
    st.subheader("Vérifier qu'il ne reste rien")
    st.caption(
        "Interroge AWS directement, sans passer par Terraform : Lambda, S3, "
        f"ECR, Glue, Athena, journaux, IAM, budget et CodeBuild, dans {REGION}. "
        "Lecture seule. Une ressource créée à la main dans une autre région "
        "n'est pas vue : ce contrôle regarde là où la démo se déploie."
    )
    if not st.button("Vérifier que tout a été supprimé"):
        return
    with st.spinner("Lecture d'AWS…"):
        try:
            controles = verification.controler(nouvelle_session())
        except (BotoCoreError, ClientError) as erreur:
            erreur_aws(erreur)
            return
    message = verification.resume(controles, REGION)
    if all(controle.propre for controle in controles):
        st.success(message, icon="✅")
    elif any(controle.restes for controle in controles):
        st.error(message, icon="❌")
    else:
        st.warning(message, icon="🟠")
    for controle in controles:
        if controle.propre:
            st.markdown(f"✅ {controle.service} : rien")
        elif controle.erreur:
            st.markdown(f"🟠 {controle.service} : {controle.erreur}")
        else:
            st.markdown(
                f"❌ {controle.service} : " + ", ".join(controle.restes)
            )


def creation_en_route(derniere: Execution | None) -> bool:
    """Une création est en cours, socle compris — et non une suppression.

    Pendant une suppression, l'application répond encore un moment : il ne
    faudrait surtout pas annoncer qu'elle est « en ligne ».
    """
    if operation().en_cours():
        return operation().titre == TITRE_CREATION
    if deploiement().en_attente() == CREER:
        return True
    return bool(derniere and derniere.fichier == CREER and not derniere.terminee)


def afficher_demo() -> bool:
    """Voyant et boutons. Dit si les données peuvent être consultées."""
    st.subheader("La démo sur AWS")
    choisir_la_chaine()
    derniere, voyant, socle = None, None, None
    try:
        derniere = lire_derniere(operation().finies)
        github, travail = True, occupee()
    except ERREURS_CHAINE as erreur:
        st.error(str(erreur))
        github, travail = False, operation().en_cours()

    if travail:
        suivre()
        # L'application est souvent en ligne bien avant la fin de la
        # vérification : on le dit, et on ouvre les onglets.
        if creation_en_route(derniere):
            try:
                voyant = voyant_pendant_la_creation(lire_etat_aws(operation().finies))
            except (BotoCoreError, ClientError):
                voyant = None  # sans réponse d'AWS, on n'annonce rien
            if voyant:
                st.markdown(f"### {PASTILLES[voyant.couleur]} {voyant.message}")
    else:
        if operation().erreur:
            st.error(f"{operation().titre} : arrêtée. {operation().erreur}")
            for etat, nom in operation().etapes:
                st.markdown(f"{ETAPES[etat]} {nom}")
        elif titre := operation().interrompue():
            st.warning(
                f"{titre} : interrompue avant la fin, par exemple parce que la "
                "page a été fermée. Refais la même demande : elle reprendra où "
                "elle s'est arrêtée."
            )
        aws = INCONNUE
        try:
            aws = lire_etat_aws(operation().finies)
            socle = lire_etat_socle(operation().finies)
        except (BotoCoreError, ClientError) as erreur:
            erreur_aws(erreur)
        except ErreurSocle as erreur:
            st.error(str(erreur))
        voyant = choisir_voyant(derniere, aws)
        if github:
            st.markdown(f"### {PASTILLES[voyant.couleur]} {voyant.message}")
        if socle:
            st.caption(SOCLES.get(socle, "Socle : en place."))
        if derniere:
            nom = "Création et tests" if derniere.fichier == CREER else "Suppression"
            st.caption(
                f"Dernière exécution : {nom}, {derniere.duree()}. "
                f"[Détail sur {chaine_choisie()}]({derniere.url})"
            )

    # Le voyant bleu s'affiche pendant le travail : les onglets s'ouvrent,
    # mais les boutons restent verrouillés jusqu'à la fin.
    libre = github and voyant is not None and not travail
    creer, supprimer = st.columns(2)
    with creer, st.form("creer"):
        st.markdown("**1. Créer et tester**")
        st.caption(
            "Crée le socle s'il manque, puis crée ou met à jour l'application, "
            "et la teste."
        )
        email = ""
        if socle in (ABSENT, PARTIEL):
            email = st.text_input(
                "Adresse e-mail pour l'alerte de budget", value=email_connu()
            )
        # Rien à cocher : le socle découle de la chaîne choisie plus haut.
        # Déployer avec CodeBuild suppose son projet, sa connexion et ses
        # journaux ; et ce qui a déjà été créé n'est jamais retiré en douce.
        avec_codebuild = chaine_choisie() == CODEBUILD or codebuild_dans_le_socle()
        if avec_codebuild:
            st.caption(
                "Le socle comprendra la chaîne CodeBuild : son projet, ses "
                "journaux et sa connexion à GitHub."
            )
        if st.form_submit_button(
            "Créer", type="primary", disabled=not (libre and socle)
        ):
            lancer(lambda: operation().creer(email, avec_codebuild))
    with supprimer, st.form("supprimer"):
        st.markdown("**2. Supprimer**")
        saisie = st.text_input(
            f"Écris {CONFIRMATION} pour effacer l'application et ses données"
        )
        avec_socle = st.checkbox(
            "Supprimer aussi le socle",
            help="Efface les images, l'état Terraform, l'accès de GitHub et de "
            "CodeBuild, et l'alerte de budget de la démo. Créer pourra tout "
            "refaire.",
            disabled=socle not in (PRESENT, PARTIEL),
        )
        rien = socle == ABSENT and voyant is not None and not voyant.application
        if st.form_submit_button("Supprimer", disabled=not libre or rien):
            lancer(
                lambda: demander_suppression(
                    saisie.strip(), avec_socle, voyant.application
                )
            )
    return bool(voyant and voyant.utilisable)


pret = afficher_demo()
afficher_verification()
if not pret:
    st.info("Les bilans et les questions s'affichent quand la démo est prête.")
    st.stop()

for onglet, afficher in zip(
    st.tabs(["Bilans", "Questions"]),
    (afficher_bilans, afficher_questions),
    strict=True,
):
    with onglet:
        try:
            afficher()
        except ErreurAppel as erreur:
            st.error(str(erreur))
        except (BotoCoreError, ClientError) as erreur:
            erreur_aws(erreur)
