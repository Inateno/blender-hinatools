Hello, ici Hina. Ceci est un petit projet que j'ai réalisé pour moi, c'est une combinaison d'outils plus ou moins utile qui me font gagner du temps pour nettoyer des scans ou éditer des stl.

Vous pouvez suivre mon travail sur instagram.com/inateno (en français et en anglais).

N'hésitez pas à me poser des questions si vous avez un doute sur l'usage de certaines fonctions :) 

PS: j'utilise majoritairement l'IA pour réaliser ces plugins, bien que j'ai un gros background de software-engineer, le but ici c'est de gagner du temps. 
Si vous voulez proposer des améliorations ou ajouts pourquoi pas ! J'ai tout mis sous un seul onglet afin d'éviter d'avoir trop d'onglet latéraux dans blender.

Enjoy!

fichier crée par IA

# Hina-tools

Un seul add-on Blender, dans l'onglet **Hina-tools** de la barre latérale (`N`). Six sections :

| Section | Rôle |
| --- | --- |
| Plan aligné | Crée un plan plaqué sur la sélection, deux fois plus grand. |
| Mesh Smoother | Lisse la zone sélectionnée en mode Édition. |
| Scan Autoplace | Pose un scan sur les axes du monde, origine en 0,0,0. |
| Alignement 3 points | Déplace les objets sources pour coller trois sommets sur trois sommets cible. |
| Fusion | Booléen direct entre deux objets, sans laisser de modifier. |
| Nettoyage fusion | Dissolution limitée sans casser le manifold, aplanissement, contrôle manifold. |

## Installer

1. `python build_zips.py` depuis la racine, si le ZIP n'est pas déjà là.
2. Dans Blender : `Edit > Preferences > Add-ons` → menu en haut à droite → **Install from Disk...**
3. Choisir `builds/Hina-tools-1.2.7.zip`, puis cocher **Hina-tools**.

Blender range l'extension sous l'identifiant `hina_tools` (un id ne peut pas contenir de tiret). Le nom affiché reste Hina-tools.

## Alignement 3 points

1. Sélectionner les objets à déplacer, puis **Sélectionner 3 points de départ**.
2. En mode Édition, cliquer les sommets A, B et C. Le bouton **X** retire un point ; les suivants remontent.
3. **OK**, vérifier la sélection. **Éditer** revient aux points de départ. Sinon sélectionner les objets cibles, puis **Suivant**.
4. Cliquer DA, DB et DC, puis **Aligner !**. Les distances A-B, A-C, B-C sont comparées à DA-DB, DA-DC, DB-DC. Si elles diffèrent, l'alignement est refusé. Sinon les objets sources bougent ensemble. La cible ne bouge pas.
5. **Valider** garde le résultat et efface les repères. **Annuler** remet les objets sources à leur place.

## Fusion

1. Mode Objet. Choisir l'opération, le solveur, l'objet 1 et l'objet 2.
2. **Prévisualiser** ajoute un booléen temporaire et passe l'objet 2 en filaire.
3. **Appliquer** écrit le résultat dans le maillage de l'objet 1 et retire le modifier.
4. **Annuler** retire la prévisualisation et rend son affichage à l'objet 2.

Deux cases concernent l'objet 2, et seulement au moment d'appliquer. **Supprimer l'objet résiduel** l'efface. **Marquer l'objet résiduel** le renomme avec le préfixe `_to_del` et le masque dans la vue. Une seule des deux peut être cochée.

Si les deux champs sont vides, l'objet actif devient l'objet 1 et l'autre maillage sélectionné devient l'objet 2.

## Nettoyage fusion

1. **Dissolution limitée sécurisée** enlève les faces coplanaires (0,5° par défaut). En mode Objet, tout le maillage est traité. En mode Édition, seule la sélection l'est, ou tout l'objet si rien n'est sélectionné. Si le volume était fermé et que la dissolution crée un N-gon troué, ces faces sont redécoupées.
2. **Aplanir la sélection** enlève les micro-marches, en mode Édition.
3. **Vérifier Manifold** affiche le diagnostic. Si le maillage n'est pas fermé, les arêtes et sommets fautifs sont sélectionnés.

Le seuil et le nombre de répétitions se règlent dans la section, ou juste après l'opération avec `F9`.
