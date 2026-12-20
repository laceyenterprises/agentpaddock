# Reconcile two offline notebook copies

The preview accepts a base snapshot and two independently edited copies.
Merge independent field edits and report conflicts when edits disagree.
A deletion beats an unchanged copy, but an edit racing a deletion needs
an explicit choice between the deleted and edited states. The preview
may hold the base value for unresolved fields. Resolving one field must
preserve automatic merges and choices for the other fields. Export order
follows the existing notebook order key and never depends on edit order.
