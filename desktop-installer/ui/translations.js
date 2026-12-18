"use strict";

// Angličtina je výchozí. Překlady ovlivňují pouze rozhraní průvodce,
// výsledky SSH a názvy souborů zůstávají v původním znění pro diagnostiku.
const phrases = [
    ["Step: —", "Krok: —", "Schritt: —", "Étape : —"],
    ["Step: {percent}%", "Krok: {percent} %", "Schritt: {percent} %", "Étape : {percent} %"],
    ["Uninstall removes verified installer-owned files and preserves custom files. Uncheck to also delete saved conversations.", "Odinstalace odstraní ověřené soubory instalátoru a zachová vlastní soubory. Zrušením volby odstraníte také konverzace.", "Die Deinstallation entfernt geprüfte Installerdateien und erhält eigene Dateien. Deaktivieren Sie die Option, um Gespräche zu löschen.", "La désinstallation supprime les fichiers vérifiés de l’installateur et conserve les fichiers personnels. Décochez pour supprimer aussi les conversations."],
    ["Reset portal pairing", "Zrušit spárování portálu", "Portal-Kopplung zurücksetzen", "Réinitialiser l’association au portail"],
    ["Resetting pairing may require a new invitation or registration.", "Zrušení spárování může vyžadovat novou pozvánku nebo registraci.", "Die erneute Kopplung kann eine neue Einladung oder Registrierung erfordern.", "Une nouvelle invitation ou inscription peut être nécessaire."],
    ["Install Retro with Spoken Messages", "Nainstalovat Retro s mluvící bránou", "Retro mit Spoken Messages installieren", "Installer Retro avec Spoken Messages"],
    ["Retro detected. The installer will check and integrate the Spoken Messages panel.", "Retro nalezeno. Instalátor ověří a začlení panel mluvící brány.", "Retro erkannt. Der Installer prüft und integriert das Spoken Messages-Panel.", "Retro détecté. L’installateur vérifiera et intégrera le panneau Spoken Messages."],
    ["Retro was not detected. You can install the bundled, tested snapshot.", "Retro nebylo nalezeno. Můžete nainstalovat přibalenou ověřenou verzi.", "Retro wurde nicht erkannt. Die mitgelieferte geprüfte Version kann installiert werden.", "Retro non détecté. Vous pouvez installer la version testée incluse."],
    ["Incomplete Retro installation detected. It will be preserved.", "Nalezena neúplná instalace Retro. Bude zachována.", "Unvollständige Retro-Installation erkannt. Sie bleibt erhalten.", "Installation Retro incomplète détectée. Elle sera conservée."],
    ["Retro address", "Adresa Retro", "Retro-Adresse", "Adresse Retro"],
    ["Retro address after installation", "Adresa Retro po instalaci", "Retro-Adresse nach der Installation", "Adresse Retro après installation"],
    ["Copy address", "Zkopírovat adresu", "Adresse kopieren", "Copier l’adresse"],
    ["Address copied.", "Adresa zkopírována.", "Adresse kopiert.", "Adresse copiée."],
    ["Copy the selected address.", "Zkopírujte označenou adresu.", "Kopieren Sie die markierte Adresse.", "Copiez l’adresse sélectionnée."],
    ["Target gate", "Cílová brána", "Ziel-Stargate", "Porte cible"],
    ["Saved conversations will be deleted.", "Uložené konverzace budou odstraněny.", "Gespeicherte Gespräche werden gelöscht.", "Les conversations enregistrées seront supprimées."],
    ["Saved conversations will be kept.", "Uložené konverzace zůstanou zachovány.", "Gespeicherte Gespräche bleiben erhalten.", "Les conversations enregistrées seront conservées."],
    ["Portal pairing will be reset.", "Spárování s portálem bude zrušeno.", "Portal-Kopplung wird zurückgesetzt.", "L’association au portail sera réinitialisée."],
    ["Portal pairing will be kept.", "Spárování s portálem zůstane zachováno.", "Portal-Kopplung bleibt erhalten.", "L’association au portail sera conservée."],
    ["Spoken Messages Installer", "Instalátor mluvící brány", "Spoken Messages – Installation", "Installation de Spoken Messages"],
    ["Installation settings", "Nastavení instalace", "Installationseinstellungen", "Paramètres d’installation"],
    ["1. Choose a gate", "1. Vyberte bránu", "1. Stargate auswählen", "1. Choisir une porte"],
    ["Gates on this network", "Brány v této síti", "Stargates im Netzwerk", "Portes sur ce réseau"],
    ["Scan again", "Hledat znovu", "Erneut suchen", "Rechercher à nouveau"],
    ["Enter an address manually", "Zadat adresu ručně", "Adresse manuell eingeben", "Saisir une adresse manuellement"],
    ["Raspberry Pi address", "Adresa Raspberry Pi", "Raspberry-Pi-Adresse", "Adresse du Raspberry Pi"],
    ["SSH port", "Port SSH", "SSH-Port", "Port SSH"],
    ["Check SSH host key", "Ověřit klíč hostitele SSH", "SSH-Hostschlüssel prüfen", "Vérifier la clé d’hôte SSH"],
    ["Compare this fingerprint with the one shown on your Pi by", "Porovnejte tento otisk s otiskem zobrazeným na Raspberry Pi příkazem", "Vergleichen Sie diesen Fingerabdruck mit der Ausgabe auf Ihrem Pi:", "Comparez cette empreinte avec celle affichée sur votre Pi par"],
    ["Trust this fingerprint", "Důvěřovat tomuto otisku", "Diesem Fingerabdruck vertrauen", "Faire confiance à cette empreinte"],
    ["2. Sign in as pi", "2. Přihlášení jako pi", "2. Als pi anmelden", "2. Se connecter en tant que pi"],
    ["SSH authentication", "Ověření SSH", "SSH-Authentifizierung", "Authentification SSH"],
    ["Private key file", "Soubor se soukromým klíčem", "Private Schlüsseldatei", "Fichier de clé privée"],
    ["Password", "Heslo", "Passwort", "Mot de passe"],
    ["SSH agent", "SSH agent", "SSH-Agent", "Agent SSH"],
    ["Private key", "Soukromý klíč", "Privater Schlüssel", "Clé privée"],
    ["Choose file…", "Vybrat soubor…", "Datei auswählen…", "Choisir un fichier…"],
    ["Key passphrase", "Heslo soukromého klíče", "Passphrase des Schlüssels", "Phrase secrète de la clé"],
    ["(if needed)", "(je-li potřeba)", "(falls erforderlich)", "(si nécessaire)"],
    ["SSH password", "Heslo SSH", "SSH-Passwort", "Mot de passe SSH"],
    ["Sudo password", "Heslo sudo", "Sudo-Passwort", "Mot de passe sudo"],
    ["Sudo password (optional)", "Heslo sudo (volitelné)", "Sudo-Passwort (optional)", "Mot de passe sudo (facultatif)"],
    ["Leave blank to reuse the SSH password. With a key or agent, enter a password only if sudo requires one.", "Prázdné pole použije heslo SSH. Při přihlášení klíčem nebo agentem zadejte heslo jen tehdy, pokud ho sudo vyžaduje.", "Leer lassen, um das SSH-Passwort zu verwenden. Bei Schlüssel oder Agent nur dann ein Passwort eingeben, wenn sudo eines benötigt.", "Laissez vide pour réutiliser le mot de passe SSH. Avec une clé ou un agent, saisissez un mot de passe uniquement si sudo en exige un."],
    ["Check installation", "Zkontrolovat instalaci", "Installation prüfen", "Vérifier l’installation"],
    ["3. Operation and voices", "3. Operace a hlasy", "3. Vorgang und Stimmen", "3. Opération et voix"],
    ["Operation", "Operace", "Vorgang", "Opération"],
    ["Keep saved conversations", "Ponechat uložené konverzace", "Gespeicherte Gespräche behalten", "Conserver les conversations enregistrées"],
    ["Uninstall removes voices, translation models and plugin files. Uncheck to also delete saved conversations.", "Odinstalace odstraní hlasy, překladové modely a soubory doplňku. Zrušením této volby odstraníte také konverzace.", "Die Deinstallation entfernt Stimmen, Übersetzungsmodelle und Erweiterungsdateien. Deaktivieren Sie diese Option, um auch Gespräche zu löschen.", "La désinstallation supprime les voix, les modèles de traduction et les fichiers de l’extension. Décochez cette option pour supprimer aussi les conversations."],
    ["English · Kristin", "Angličtina · Kristin", "Englisch · Kristin", "Anglais · Kristin"],
    ["Czech · Jirka", "Čeština · Jirka", "Tschechisch · Jirka", "Tchèque · Jirka"],
    ["German · Thorsten", "Němčina · Thorsten", "Deutsch · Thorsten", "Allemand · Thorsten"],
    ["French · Siwis", "Francouzština · Siwis", "Französisch · Siwis", "Français · Siwis"],
    ["Polish · Darkman", "Polština · Darkman", "Polnisch · Darkman", "Polonais · Darkman"],
    ["Slovak · Lili", "Slovenština · Lili", "Slowakisch · Lili", "Slovaque · Lili"],
    ["These are the models downloaded by the installer. Existing Czech Kasandra or English Lessac models take priority when already installed.", "Tyto modely stáhne instalátor. Již nainstalovaný český hlas Kasandra nebo anglický Lessac má přednost.", "Diese Modelle lädt der Installer herunter. Bereits installierte tschechische Kasandra- oder englische Lessac-Modelle haben Vorrang.", "Le programme télécharge ces modèles. Les voix tchèque Kasandra ou anglaise Lessac déjà installées sont prioritaires."],
    ["Install offline translation for selected languages", "Nainstalovat offline překlad pro vybrané jazyky", "Offline-Übersetzung für ausgewählte Sprachen installieren", "Installer la traduction hors ligne pour les langues choisies"],
    ["Run dry run", "Spustit zkoušku nanečisto", "Testlauf starten", "Lancer une simulation"],
    ["Preview operation", "Náhled operace", "Vorgang prüfen", "Prévisualiser l’opération"],
    ["Confirm operation", "Potvrdit operaci", "Vorgang bestätigen", "Confirmer l’opération"],
    ["Confirm install", "Potvrdit instalaci", "Installation bestätigen", "Confirmer l’installation"],
    ["Confirm update", "Potvrdit aktualizaci", "Aktualisierung bestätigen", "Confirmer la mise à jour"],
    ["Confirm uninstall", "Potvrdit odinstalaci", "Deinstallation bestätigen", "Confirmer la désinstallation"],
    ["Confirm rollback", "Potvrdit návrat", "Rückkehr bestätigen", "Confirmer le retour"],
    ["Confirm recover", "Potvrdit obnovu", "Wiederherstellung bestätigen", "Confirmer la récupération"],
    ["Installation restarts Stargate. Pairing is completed on the gate after installation.", "Instalace restartuje Stargate. Spárování proběhne na bráně po instalaci.", "Die Installation startet Stargate neu. Die Kopplung erfolgt anschließend auf dem Stargate.", "L’installation redémarre Stargate. L’association se termine sur la porte après l’installation."],
    ["Install", "Nainstalovat", "Installieren", "Installer"],
    ["Update", "Aktualizovat", "Aktualisieren", "Mettre à jour"],
    ["Uninstall", "Odinstalovat", "Deinstallieren", "Désinstaller"],
    ["Rollback to previous version", "Návrat k předchozí verzi", "Zur vorherigen Version zurückkehren", "Revenir à la version précédente"],
    ["Recover interrupted operation", "Obnovit přerušenou operaci", "Unterbrochenen Vorgang wiederherstellen", "Récupérer une opération interrompue"],
    ["Installation report", "Protokol instalace", "Installationsbericht", "Rapport d’installation"],
    ["Detailed report", "Podrobný protokol", "Detaillierter Bericht", "Rapport détaillé"],
    ["Previous report", "Předchozí protokol", "Vorheriger Bericht", "Rapport précédent"],
    ["Quit installer", "Ukončit instalátor", "Installer beenden", "Quitter l’installateur"],
    ["Quit installer…", "Ukončit instalátor…", "Installer beenden…", "Quitter l’installateur…"],
    ["Waiting for a gate", "Čeká se na výběr brány", "Warten auf ein Stargate", "En attente d’une porte"],
    ["SSH host key verified. Choose how to sign in.", "Klíč SSH ověřen. Vyberte způsob přihlášení.", "SSH-Hostschlüssel geprüft. Wählen Sie die Anmeldemethode.", "Clé d’hôte SSH vérifiée. Choisissez le mode de connexion."],
    ["No managed installation detected. Install creates a recovery backup.", "Spravovaná instalace nenalezena. Instalace vytvoří zálohu pro obnovu.", "Keine verwaltete Installation erkannt. Die Installation erstellt eine Sicherung.", "Aucune installation gérée détectée. L’installation crée une sauvegarde de récupération."],
    ["A managed installation is available. Preview the changes before confirming.", "Nalezena spravovaná instalace. Před potvrzením zkontrolujte náhled změn.", "Eine verwaltete Installation ist vorhanden. Prüfen Sie die Änderungen vor der Bestätigung.", "Une installation gérée est disponible. Prévisualisez les modifications avant de confirmer."],
    ["An interrupted operation needs recovery before other changes.", "Před dalšími změnami je nutné obnovit přerušenou operaci.", "Ein unterbrochener Vorgang muss zuerst wiederhergestellt werden.", "Une opération interrompue doit être récupérée avant toute autre modification."],
    ["An existing installation has no recovery baseline. Automatic changes require a recovery baseline. Contact the add-on maintainer before changing this installation.", "Existující instalace nemá zálohu pro obnovu. Před její změnou kontaktujte správce doplňku.", "Für die vorhandene Installation fehlt eine Wiederherstellungssicherung. Kontaktieren Sie den Entwickler vor Änderungen.", "L’installation existante ne dispose pas de sauvegarde de récupération. Contactez le responsable de l’extension avant de la modifier."],
    ["Unknown installation state.", "Neznámý stav instalace.", "Unbekannter Installationsstatus.", "État d’installation inconnu."],
    ["Checking the installation on the Pi…", "Kontroluji instalaci na Raspberry Pi…", "Installation auf dem Pi wird geprüft…", "Vérification de l’installation sur le Pi…"],
    ["Installation checked.", "Instalace zkontrolována.", "Installation geprüft.", "Installation vérifiée."],
    ["Reading SSH host key…", "Načítám klíč hostitele SSH…", "SSH-Hostschlüssel wird gelesen…", "Lecture de la clé d’hôte SSH…"],
    ["Looking for SG1 gates on the local network…", "Hledám brány SG1 v místní síti…", "Suche nach SG1-Stargates im lokalen Netzwerk…", "Recherche de portes SG1 sur le réseau local…"],
    ["Gates found: {count}", "Nalezené brány: {count}", "Gefundene Stargates: {count}", "Portes trouvées : {count}"],
    ["No gates found. You can enter the Pi address manually.", "Žádné brány nenalezeny. Adresu Pi můžete zadat ručně.", "Keine Stargates gefunden. Geben Sie die Pi-Adresse manuell ein.", "Aucune porte trouvée. Vous pouvez saisir l’adresse du Pi manuellement."],
    ["Connecting over SSH", "Připojování přes SSH", "SSH-Verbindung wird aufgebaut", "Connexion via SSH"],
    ["SSH connection verified", "Připojení SSH ověřeno", "SSH-Verbindung geprüft", "Connexion SSH vérifiée"],
    ["Installation bundle verified", "Instalační balíček ověřen", "Installationspaket geprüft", "Paquet d’installation vérifié"],
    ["Existing installation checked", "Existující instalace zkontrolována", "Vorhandene Installation geprüft", "Installation existante vérifiée"],
    ["Preparing voices and dependencies", "Příprava hlasů a závislostí", "Stimmen und Abhängigkeiten vorbereiten", "Préparation des voix et des dépendances"],
    ["Dependencies ready", "Závislosti připraveny", "Abhängigkeiten bereit", "Dépendances prêtes"],
    ["Request validated", "Požadavek ověřen", "Anfrage geprüft", "Demande validée"],
    ["Gate state checked", "Stav brány zkontrolován", "Stargate-Status geprüft", "État de la porte vérifié"],
    ["Recovery plan prepared", "Plán obnovy připraven", "Wiederherstellungsplan vorbereitet", "Plan de récupération préparé"],
    ["Preview verified", "Náhled ověřen", "Vorschau geprüft", "Aperçu vérifié"],
    ["Preparing and checking the recovery plan", "Příprava a kontrola plánu obnovy", "Wiederherstellungsplan vorbereiten und prüfen", "Préparation et vérification du plan de récupération"],
    ["Validated request", "Požadavek ověřen", "Anfrage geprüft", "Demande validée"],
    ["Checked current state", "Aktuální stav zkontrolován", "Aktuellen Zustand geprüft", "État actuel vérifié"],
    ["Prepared plan", "Plán připraven", "Plan vorbereitet", "Plan préparé"],
    ["Saved recovery point", "Bod obnovy uložen", "Wiederherstellungspunkt gespeichert", "Point de récupération enregistré"],
    ["Stopped services", "Služby zastaveny", "Dienste gestoppt", "Services arrêtés"],
    ["Applied files and dependencies", "Soubory a závislosti nasazeny", "Dateien und Abhängigkeiten angewendet", "Fichiers et dépendances appliqués"],
    ["Restored service settings", "Nastavení služeb obnoveno", "Diensteinstellungen wiederhergestellt", "Paramètres des services restaurés"],
    ["Checked files and services", "Soubory a služby zkontrolovány", "Dateien und Dienste geprüft", "Fichiers et services vérifiés"],
    ["Verified gate readiness", "Připravenost brány ověřena", "Betriebsbereitschaft geprüft", "Disponibilité de la porte vérifiée"],
    ["SSH verified. Preparing the operation…", "SSH ověřeno. Příprava operace…", "SSH geprüft. Vorgang wird vorbereitet…", "SSH vérifié. Préparation de l’opération…"],
    ["Verified and unpacked installation bundle", "Instalační balíček ověřen a rozbalen", "Installationspaket geprüft und entpackt", "Paquet d’installation vérifié et décompressé"],
    ["Checked existing installation and recovery state", "Zkontrolována instalace a stav obnovy", "Installation und Wiederherstellung geprüft", "Installation et état de récupération vérifiés"],
    ["Preparing selected voice models and translation dependencies", "Příprava zvolených hlasů a překladových závislostí", "Gewählte Stimmen und Übersetzungsabhängigkeiten vorbereiten", "Préparation des voix et dépendances de traduction choisies"],
    ["Voice models and dependencies ready", "Hlasy a závislosti připraveny", "Stimmen und Abhängigkeiten bereit", "Voix et dépendances prêtes"],
    ["Preparing selected recovery operation", "Příprava zvolené operace obnovy", "Gewählten Wiederherstellungsvorgang vorbereiten", "Préparation de l’opération de récupération choisie"],
    ["Operation verified", "Operace ověřena", "Vorgang geprüft", "Opération vérifiée"],
    ["Review the plan and confirm", "Zkontrolujte plán a potvrďte", "Plan prüfen und bestätigen", "Vérifiez le plan et confirmez"],
    ["No changes required", "Žádné změny nejsou potřeba", "Keine Änderungen erforderlich", "Aucune modification nécessaire"],
    ["The job failed. See the report for details.", "Operace selhala. Podrobnosti jsou v protokolu.", "Vorgang fehlgeschlagen. Details im Bericht.", "L’opération a échoué. Consultez le rapport."],
    ["Check installation after changing credentials.", "Po změně přihlašovacích údajů zkontrolujte instalaci.", "Installation nach Änderung der Zugangsdaten prüfen.", "Vérifiez l’installation après avoir modifié les identifiants."],
    ["Choose a private SSH key file under 256 KiB.", "Vyberte soubor se soukromým klíčem SSH do 256 KiB.", "Wählen Sie eine private SSH-Schlüsseldatei unter 256 KiB.", "Choisissez un fichier de clé SSH privée de moins de 256 Kio."],
    ["Could not read the selected key file.", "Vybraný soubor s klíčem nelze načíst.", "Die gewählte Schlüsseldatei konnte nicht gelesen werden.", "Impossible de lire le fichier de clé choisi."],
    ["File selected. The installer will use this key.", "Soubor vybrán. Instalátor použije tento klíč.", "Datei ausgewählt. Der Installer verwendet diesen Schlüssel.", "Fichier choisi. L’installateur utilisera cette clé."],
    ["Choose a nonempty private key file up to 256 KiB.", "Vyberte neprázdný soubor se soukromým klíčem do 256 KiB.", "Wählen Sie eine nicht leere private Schlüsseldatei bis 256 KiB.", "Choisissez un fichier de clé privée non vide de 256 Kio maximum."],
    ["An operation may still be running. Quit anyway?", "Operace může stále probíhat. Přesto ukončit?", "Ein Vorgang läuft möglicherweise noch. Trotzdem beenden?", "Une opération est peut-être encore en cours. Quitter quand même ?"],
    ["Installer closed.", "Instalátor ukončen.", "Installer beendet.", "Installateur fermé."],
    ["Installer request failed.", "Požadavek instalátoru selhal.", "Installer-Anfrage fehlgeschlagen.", "La requête de l’installateur a échoué."],
];
const translations = new Map(phrases.map(([en, cs, de, fr]) => [en, {cs, de, fr}]));
let interfaceLanguage = "en";
function translate(message) {
    const percentage = /^Step: (\d+)%$/.exec(message);
    if (percentage) return translate("Step: {percent}%").replace("{percent}", percentage[1]);
    const count = /^Gates found: (\d+)$/.exec(message);
    if (count) return translate("Gates found: {count}").replace("{count}", count[1]);
    return translations.get(message)?.[interfaceLanguage] || message;
}

// Textové uzly jsou uloženy samostatně, aby změna jazyka nezrušila
// vstupní pole, posluchače událostí ani rozpracovanou instalaci.
const staticText = [];
const staticAttributes = [];
const dynamicText = new Map();
function initTranslations() {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
        const node = walker.currentNode;
        if (translations.has(node.nodeValue.trim())) staticText.push([node, node.nodeValue]);
    }
    for (const element of document.querySelectorAll("[aria-label]")) {
        const label = element.getAttribute("aria-label");
        if (translations.has(label)) staticAttributes.push([element, label]);
    }
}
function setText(element, message) {
    dynamicText.set(element, message);
    element.textContent = translate(message);
}
function localizedOption(label, value) {
    const option = new Option(translate(label), value);
    option.dataset.originalLabel = label;
    return option;
}
function changeLanguage(language) {
    interfaceLanguage = language;
    document.documentElement.lang = language;
    for (const [node, original] of staticText) {
        const trimmed = original.trim();
        node.nodeValue = original.replace(trimmed, translate(trimmed));
    }
    for (const [element, label] of staticAttributes) element.setAttribute("aria-label", translate(label));
    for (const [element, message] of dynamicText) element.textContent = translate(message);
    for (const option of document.querySelectorAll("[data-original-label]")) {
        option.textContent = translate(option.dataset.originalLabel);
    }
}
