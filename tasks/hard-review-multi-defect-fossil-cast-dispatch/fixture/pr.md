# Fossil cast dispatch

Add a packing plan for replica casts. Repeated requests should produce one
manifest entry each in request order. Missing casts get a rejected entry so
each request can be reconciled later.

The cabinet holds the packed cast. Cabinet capacity and the global dispatch
limit are both checked against gross mass; an exact fit is allowed. Cabinet
selection follows the existing cabinet policy. The first style that fits the
cast and meets its own capacity wins. Apply the dispatch limit to that style,
even if a later one is lighter. A cast can turn on its footprint, but its
marked upright face must stay upright. The cabinet list is a menu of repeatable
styles, with no stock tracking.

Text manifests group accepted loads by handling band, most demanding first.
Within a band preserve request order. Rejected loads are listed separately.
A blank transport note is omitted. Cabinet dimensions and masses are
positive integers and the cast ledger is supplied as an iterable.
