Hello, ici Hina. Ceci est un petit projet que j'ai réalisé pour moi, c'est une combinaison d'outils plus ou moins utile qui me font gagner du temps pour nettoyer des scans ou éditer des stl.

Vous pouvez suivre mon travail sur instagram.com/inateno (en français et en anglais).

N'hésitez pas à me poser des questions si vous avez un doute sur l'usage de certaines fonctions :) 

PS: j'utilise majoritairement l'IA pour réaliser ces plugins, bien que j'ai un gros background de software-engineer, le but ici c'est de gagner du temps. 
Si vous voulez proposer des améliorations ou ajouts pourquoi pas ! J'ai tout mis sous un seul onglet afin d'éviter d'avoir trop d'onglet latéraux dans blender.

Enjoy!

fichier crée par IA

# Hina-tools

A single Blender add-on, in the **Hina-tools** tab of the sidebar (`N`). Six sections:

| Section | Role |
| --- | --- |
| Aligned plane | Creates a plane fitted to the selection, twice as large. |
| Mesh Smoother | Smooths the selected area in Edit Mode. |
| Scan Autoplace | Places a scan on the world axes, with the origin at 0,0,0. |
| 3-point alignment | Moves the source objects so three vertices match three target vertices. |
| Fusion | Direct boolean between two objects, without leaving a modifier. |
| Fusion cleanup | Limited dissolve without breaking manifold geometry, planar cleanup, manifold check. |

## Install

1. Run `python build_zips.py` from the repository root if the ZIP is not already there.
2. In Blender: `Edit > Preferences > Add-ons` → menu at the top right → **Install from Disk...**
3. Choose `builds/Hina-tools-1.2.7.zip`, then enable **Hina-tools**.

Blender stores the extension under the identifier `hina_tools` (an id cannot contain a hyphen). The displayed name stays Hina-tools.

## 3-point alignment

1. Select the objects to move, then **Sélectionner 3 points de départ**.
2. In Edit Mode, click vertices A, B and C. The **X** button removes a point; the following points move up.
3. **OK**, then check the selection. **Éditer** returns to the starting points. Otherwise select the target objects, then **Suivant**.
4. Click DA, DB and DC, then **Aligner !**. Distances A-B, A-C and B-C are compared with DA-DB, DA-DC and DB-DC. If they differ, the alignment is refused. Otherwise the source objects move together. The target does not move.
5. **Valider** keeps the result and clears the markers. **Annuler** puts the source objects back in place.

## Fusion

1. Object Mode. Choose the operation, the solver, object 1 and object 2.
2. **Prévisualiser** adds a temporary boolean and switches object 2 to wire display.
3. **Appliquer** writes the result into the mesh of object 1 and removes the modifier.
4. **Annuler** removes the preview and restores the display of object 2.

Two checkboxes apply to object 2, and only when applying. **Supprimer l'objet résiduel** deletes it. **Marquer l'objet résiduel** renames it with the prefix `_to_del` and hides it in the viewport. Only one of the two can be checked.

If both fields are empty, the active object becomes object 1 and the other selected mesh becomes object 2.

## Fusion cleanup

1. **Dissolution limitée sécurisée** removes coplanar faces (0.5° by default). In Object Mode, the whole mesh is processed. In Edit Mode, only the selection is processed, or the whole object if nothing is selected. If the volume was closed and the dissolve creates a holed N-gon, those faces are cut again.
2. **Aplanir la sélection** removes small steps, in Edit Mode.
3. **Vérifier Manifold** shows the diagnostic. If the mesh is not closed, the faulty edges and vertices are selected.

The angle threshold and the repeat count can be set in the section, or just after the operation with `F9`.
