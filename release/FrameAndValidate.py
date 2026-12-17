#!/usr/bin/env python3
# >>> CDIF-SYNC GENERATED >>>
# GENERATED FILE -- DO NOT EDIT.
# Synced from CDIF/validation/tools/FrameAndValidate.py (the normative source).
# Edit there, then run:  python tools/sync_frameandvalidate.py --apply
# src-sha256: dae634c5feafe53433f35ec9ff0b244758b6ccc86e143215cb4bf2459f8b8824
# <<< CDIF-SYNC GENERATED <<<

"""
CDIF JSON-LD Framing and Validation Script

Frames a CDIF JSON-LD document into a tree and validates it against a JSON
Schema. Works for any CDIF profile: the schema and frame default to the single
*Schema*.json / *-frame.jsonld found next to this script.

Usage:
    python FrameAndValidate.py <input.jsonld> [-o framed.json] [-v]
                               [--schema schema.json] [--frame frame.jsonld]
"""

import collections
import copy
import json
import argparse
import sys
from pathlib import Path
from pyld import jsonld
import jsonschema
from jsonschema import Draft202012Validator

# Configure the requests-based document loader
jsonld.set_document_loader(jsonld.requests_document_loader())

SCRIPT_DIR = Path(__file__).parent

# Properties that should always be arrays per the CDIF schemas. This is the
# UNION across all CDIF profiles -- wrapping a property that is absent from a
# given document is a harmless no-op, so one list serves every profile.
ARRAY_PROPERTIES = [
    # schema.org properties -- wrapped to array at any nesting level
    'schema:contributor',
    'schema:distribution',
    'schema:license',
    'schema:conditionsOfAccess',
    'schema:keywords',
    'schema:additionalType',
    'schema:sameAs',
    'schema:provider',
    'schema:funding',
    'schema:variableMeasured',
    'schema:spatialCoverage',
    'schema:temporalCoverage',
    'schema:relatedLink',
    'schema:hasPart',
    'schema:publishingPrinciples',
    'schema:potentialAction',
    'schema:httpMethod',
    'schema:contentType',
    'schema:query-input',
    'schema:participant',
    'schema:additionalProperty',
    # cdif:name is here for CDIF 1.1 records only. The 1.1 schemas type it as an
    # array at every site and a string at none, so restoring the array is
    # unambiguous there. CDIF 2.0 replaced it with a single-string schema:name on
    # 2026-12-14 (mBB #201) and no 2.0 schema constrains cdif:name any more, so
    # wrapping a leftover one changes no 2.0 verdict. Do not add schema:name here:
    # it is a plain string everywhere.
    'cdif:name',
    # An activity commonly uses several instruments in one role, so the
    # profiles pin prov:used's schema:instrument wrapper to an array.
    # Framing collapses a one-instrument list back to a bare object and
    # the document then fails a schema it actually satisfies -- every
    # XAS release example failed this way while being correct on disk.
    'schema:instrument',
    # PROV properties
    'prov:wasGeneratedBy',
    'prov:wasDerivedFrom',
    'prov:used',
    # ODRL properties (CDIF Access). type: array at every site in the odrlProperties
    # blocks and on cdifAccess's schema:distribution item, so an Offer with one
    # permission, or a rule with one constraint, framed to a bare object and failed
    # the schema it satisfies.
    'odrl:hasPolicy',
    'odrl:permission',
    'odrl:prohibition',
    'odrl:obligation',
    'odrl:duty',
    'odrl:constraint',
    'odrl:consequence',
    'odrl:remedy',
    'odrl:refinement',
    'odrl:partOf',
    # DQV properties
    'dqv:hasQualityMeasurement',
    # Dublin Core properties
    'dcterms:conformsTo',
    # DDI-CDI / CDIF data-description & data-structure properties (2026)
    'cdi:hasPhysicalMapping',
    'cdi:uses',
    'cdi:physicalDataType',
    'cdif:function',
    'cdi:takesSentinelValuesFrom',
    'cdi:statistic',
    'cdif:hasPhysicalMapping',
    'cdif:uses',
    # cdif:uses was renamed cdif:uses_Concept in 2.0 (mBB review F4); type: array at all
    # three sites (InstanceVariable, RepresentedVariable, UnitType). cdif:uses stays for
    # 1.1 documents.
    'cdif:uses_Concept',
    'cdif:recommendedDataType',
    'cdif:isComposedOf',
    # type: array at all three of its sites in cdifDataStructure (DataStructure,
    # DimensionalDataStructure, WideDataStructure), so a structure carrying ONE
    # foreign key framed to a bare object and failed its own schema. Note
    # cdif:has_PrimaryKey is deliberately NOT here: it is a $ref to a single
    # object, so wrapping it would break the case this fixes.
    'cdif:has_ForeignKey',
    'cdif:has_Statistics',
    'cdif:has_CategoryStatistics',
    'cdif:appliesTo',
    'cdif:indexedBy',
    'cdif:statistics',
    # 2.0 property names (D29, D41). The spellings above stay for 1.1 documents.
    'cdif:hasDataStructureComponent',
    'cdif:hasForeignKey',
    'cdif:hasStatistics',
    'cdif:hasCategoryStatistics',
    'cdif:usesConcept',
    'cdif:takesSentinelValuesFrom',
    'cdif:statistic',
    'cdif:lineTerminator',
    # Arrays since the accepted toolkit decisions (mBB #191; S35, S46, C5). Each is
    # type: array at every site that declares it.
    'schema:termsOfService',
    'geosparql:asWKT',
    'cdif:usesDimensionGroup',
    'cdif:hasDimensionComponent',
    # SKOS properties (codelist / conceptscheme profiles)
    'skos:hasTopConcept',
    'skos:inScheme',
    'skos:broader',
    'skos:narrower',
    'skos:related',
    'skos:broadMatch',
    'skos:narrowMatch',
    'skos:relatedMatch',
    'skos:exactMatch',
    'skos:closeMatch',
    'skos:altLabel',
    'skos:hiddenLabel',
    'skos:note',
    'skos:scopeNote',
    'skos:changeNote',
    'skos:editorialNote',
    'skos:historyNote',
    'skos:example',

    # --- 2026-10-01 sweep -------------------------------------------------
    # Every property below is `type: array` at EVERY site that declares it in
    # metadataBuildingBlocks/_sources (93 schema.yaml files, archive excluded),
    # and was absent from this list. JSON-LD compaction flattens any
    # single-valued array, so each one failed its own schema the first time a
    # document happened to carry exactly one value -- which is how
    # cdif:has_ForeignKey was found, by accident rather than by a check.
    #
    # Demonstrated rather than assumed: reducing
    # exampleCDIFDataStructureMinimal.json to ONE cdi:has_DataStructureComponent
    # framed it to a bare object and failed validation with
    # "cdi:has_DataStructureComponent: [type]". The mechanism is compaction, not
    # anything property-specific, so it applies uniformly to the rest.
    #
    # Properties that are an array in some schemas and a scalar in others are
    # DELIBERATELY EXCLUDED -- 44 of them, including cdi:name, cdi:displayLabel,
    # schema:identifier and skos:notation. This list is keyed on name alone, so
    # wrapping those would break their scalar sites; they need parent_key /
    # type_list keying instead. Do not "finish the sweep" by adding them.
    'bios:computationalTool',
    'bios:labEquipment',
    'bios:parameterValue',
    'bios:reagent',
    'cdi:availableLanguage',
    'cdi:commonalityCode',
    'cdi:copyright',
    'cdi:corrections',
    'cdi:entityProduced',
    'cdi:entityUsed',
    'cdi:entryReference',
    'cdi:entryValue',
    'cdi:excludes',
    'cdi:explanatoryNotes',
    'cdi:futureNotes',
    'cdi:groups',
    'cdi:hasContact',
    'cdi:hasInternal',
    'cdi:hasRulingBy',
    'cdi:hasSource',
    'cdi:hasSubActivity',
    'cdi:hasSubStep',
    'cdi:hasTarget',
    'cdi:has_Category',
    'cdi:has_CategoryPosition',
    'cdi:has_ClassificationIndexEntry',
    'cdi:has_ClassificationIndexEntryPosition',
    'cdi:has_ClassificationItem',
    'cdi:has_ClassificationItemPosition',
    'cdi:has_Code',
    'cdi:has_CodePosition',
    'cdi:has_ComponentPosition',
    'cdi:has_DataPoint',
    'cdi:has_DataStructureComponent',
    'cdi:has_DimensionComponent',
    'cdi:has_ForeignKey',
    'cdi:has_InstanceVariable',
    'cdi:has_InstanceVariableMap',
    'cdi:has_Key',
    'cdi:has_LogicalRecord',
    'cdi:has_LogicalRecordRelationship',
    'cdi:has_PhysicalMapping',
    'cdi:has_PhysicalMappingPosition',
    'cdi:has_Step',
    'cdi:isBasedOn',
    'cdi:isBoundedBy',
    'cdi:isComposedOf',
    'cdi:isIndexedBy',
    'cdi:isPredecessorOf',
    'cdi:isSuccessorOf',
    'cdi:line',
    'cdi:lineTerminator',
    'cdi:mappingLabel',
    'cdi:maps',
    'cdi:operatesOn',
    'cdi:organizes',
    'cdi:performs',
    'cdi:produces',
    'cdi:qualifies',
    'cdi:receives',
    'cdi:recommendedDataType',
    'cdi:standard',
    'cdi:updateChanges',
    'cdi:uses_InstanceValue',
    'cdi:variableFunction',
    'cdif:has_Concept',
    'cdif:isDefinedBy_Concept',
    'cdif:semantic',
    'oas:content',
    'oas:enum',
    'oas:parameters',
    'oas:response',
    'prov:generated',
    'prov:wasAssociatedWith',
    'prov:wasInformedBy',
    'schema:category',
    # Array-only at every CDIF 2.0 site since 2026-12-14 (mBB #202): each takes
    # several vocabulary values, and a single bare value no longer validates.
    # serviceType, motivatedBy and statType were ONE value in CDIF 1.1;
    # restore_cdif_1_scalars puts that back for a record that declares only
    # 1.x profiles. The rest are in no 1.1 schema.
    # dqv:isMeasurementOf is not here: a quality measurement names ONE measure
    # in every CDIF version, so its value is left as compaction gives it.
    'schema:serviceType',
    'oa:motivatedBy',
    'schema:statType',
    'schema:measurementMethod',
    'schema:programmingLanguage',
    'nde:species',
    'schema:healthCondition',
    'schema:infectiousAgent',
    'nde:cellType',
    'cdifniaid:assayformat',
    'schema:hasDefinedTerm',
    'schema:step',
    'skos:member',
]

# Properties that are arrays only in specific contexts (not globally) are handled
# via context-aware logic in remove_nulls_and_normalize():
# - schema:measurementTechnique: array at root, scalar inside variableMeasured
# - schema:encodingFormat / schema:alternateName: arrays everywhere in CDIF 2.0. In
#   CDIF 1.1 the first is a string on an EntryPoint and an OpenAPI content item and
#   the second a string on a Person or Organization (restore_cdif_1_scalars)
# - schema:propertyID: array inside variableMeasured items

# Term mappings: unprefixed -> prefixed (to match schema expectations)
TERM_MAPPINGS = {
    'conformsTo': 'dcterms:conformsTo',
    'wasGeneratedBy': 'prov:wasGeneratedBy',
    'wasDerivedFrom': 'prov:wasDerivedFrom',
    'used': 'prov:used',
    'hasQualityMeasurement': 'dqv:hasQualityMeasurement',
    'isMeasurementOf': 'dqv:isMeasurementOf',
    'hasGeometry': 'geosparql:hasGeometry',
    'asWKT': 'geosparql:asWKT',
    'checksum': 'spdx:checksum',
    'algorithm': 'spdx:algorithm',
    'checksumValue': 'spdx:checksumValue',
    'hasBeginning': 'time:hasBeginning',
    'hasEnd': 'time:hasEnd',
    'inTimePosition': 'time:inTimePosition',
    'hasTRS': 'time:hasTRS',
    'numericPosition': 'time:numericPosition'
}

# Output context for compaction - uses explicit term mappings to avoid prefix conflicts
OUTPUT_CONTEXT = {
    # Namespace prefixes
    "schema": "http://schema.org/",
    "cdi": "http://ddialliance.org/Specification/DDI-CDI/1.1/RDF/",
    # cdif: was missing entirely, so every cdif:-namespaced property came out
    # of compaction as a full IRI -- 19 of them on a data-structure document.
    "cdif": "https://w3id.org/cdif/",
    "csvw": "http://www.w3.org/ns/csvw#",
    "ada": "https://ada.astromat.org/metadata/",
    # xas: is a CDIF sub-namespace, not an Astromat one. mBB binds it to
    # w3id (23 context.jsonld + 41 examples agree); this used to say
    # https://ada.astromat.org/metadata/xas/, which denotes something else.
    # Compaction prefers the longest match, so xas: still wins over cdif:.
    "xas": "https://w3id.org/cdif/xas/",
    "nxs": "https://manual.nexusformat.org/classes/",

    # Explicit term mappings for other vocabularies (avoids prefix conflicts)
    "conformsTo": "http://purl.org/dc/terms/conformsTo",
    "wasGeneratedBy": "http://www.w3.org/ns/prov#wasGeneratedBy",
    "wasDerivedFrom": "http://www.w3.org/ns/prov#wasDerivedFrom",
    "used": "http://www.w3.org/ns/prov#used",
    "Activity": "http://www.w3.org/ns/prov#Activity",
    "hasQualityMeasurement": "http://www.w3.org/ns/dqv#hasQualityMeasurement",
    "isMeasurementOf": "http://www.w3.org/ns/dqv#isMeasurementOf",
    "QualityMeasurement": "http://www.w3.org/ns/dqv#QualityMeasurement",
    "hasGeometry": "http://www.opengis.net/ont/geosparql#hasGeometry",
    "asWKT": "http://www.opengis.net/ont/geosparql#asWKT",
    "wktLiteral": "http://www.opengis.net/ont/geosparql#wktLiteral",
    "checksum": "http://spdx.org/rdf/terms#checksum",
    "algorithm": "http://spdx.org/rdf/terms#algorithm",
    "checksumValue": "http://spdx.org/rdf/terms#checksumValue",
    "hasBeginning": "http://www.w3.org/2006/time#hasBeginning",
    "hasEnd": "http://www.w3.org/2006/time#hasEnd",
    "inTimePosition": "http://www.w3.org/2006/time#inTimePosition",
    "hasTRS": "http://www.w3.org/2006/time#hasTRS",
    "numericPosition": "http://www.w3.org/2006/time#numericPosition",
    "ProperInterval": "http://www.w3.org/2006/time#ProperInterval",
    "Instant": "http://www.w3.org/2006/time#Instant",
    "TimePosition": "http://www.w3.org/2006/time#TimePosition"
}

# Frame without context - uses full IRIs
FRAME_TEMPLATE = {
    "@type": "http://schema.org/Dataset",
    "@embed": "@always"
}


def is_bare_id_reference(obj):
    """Check if an object is a bare @id reference (only has @id property)"""
    if not obj or not isinstance(obj, dict):
        return False
    keys = list(obj.keys())
    return len(keys) == 1 and keys[0] == '@id'


# --- Bare-DataStructure normalizations -------------------------------------
# These run ONLY on documents rooted directly on a DDI-CDI data-structure type
# (the cdi:has_DataStructureComponent grammar), never on Dataset / manifest /
# data-description docs, where the same keys are typed differently (e.g.
# cdif:qualifies is an array here but a single object in cdifDataDescription).
STRUCTURE_ROOT_TYPES = frozenset({
    'DataStructure', 'DimensionalDataStructure',
    'LongDataStructure', 'WideDataStructure',
})

# Keys whose value is an id-reference to another node, never an inline copy of
# it. Framing with @embed:@always inlines the whole target; these get collapsed
# back to a bare {@id} because the full node is retained at its own slot (or is
# an external resource) and the tightened schemas type these slots as {@id}-only
# references. collapse_reference_slots checks that premise per node: a copy is
# collapsed only when a copy of the same @id with the same properties survives
# elsewhere, and is otherwise left inline for the schema to judge. The collapse
# runs on EVERY doc type (last step of frame_cdif_document), not just
# bare-structure docs -- cdif:qualifies also appears in dataset-rooted
# data-description docs, and schema:about (manifest part -> documented file) /
# schema:result (activity -> produced entity) are reference slots on manifest /
# provenance / dataset docs.
#
# A key belongs here ONLY when its target node is defined elsewhere in the
# document, so dropping the framing-embedded copy back to a bare {@id} is
# non-lossy. (prov:wasDerivedFrom is deliberately NOT here: in the examples its
# target is defined nowhere else, so a labelled {@id, schema:name} there is an
# authoring error -- fix the example to a bare {@id} or a full Reference with
# @type + schema:url -- not something the harness should silently collapse.)
REFERENCE_ONLY_KEYS = (
    'cdif:qualifies', 'cdi:refersTo',
    'schema:about', 'schema:result',
    # On an InstanceVariable this is an objectReference -- @id and nothing
    # else -- because the represented-variable-level properties are defined
    # once on the RepresentedVariable and deliberately not duplicated. The
    # RV node itself is reached through the data structure's components, so
    # collapsing the framing-embedded copy is non-lossy. This is the
    # InstanceVariable's property only. A component's variable link has the
    # same name in 2.0 and may legitimately be inline, so the 2.0 spelling is
    # keyed on the InstanceVariable class in CLASS_REFERENCE_ONLY_KEYS below
    # and must NOT be added here. (This is the 1.1 spelling, where the two
    # links were named differently.)
    'cdif:isDefinedBy_RepresentedVariable',
    # Sealed {@id} in cdifPhysicalMapping -- its own description reads
    # "Reference to a variable defined in schema:variableMeasured", so the
    # target is always present elsewhere and collapsing the framing-embedded
    # copy is non-lossy.
    'cdif:formats_InstanceVariable',
    # A key names variables that are declared once (in schema:variableMeasured)
    # and referenced from each ComponentPosition, so the framing-embedded copy
    # is never the only copy. Safe under a name-keyed collapse because every
    # definition of this name permits a bare reference: the three CDIF sites
    # (cdifKey, and ForeignKey / PrimaryKey in cdifDataStructure) are now
    # objectReference-only, and the eleven canonical ddiProperties sites are
    # anyOf[inline, ddicdiDataTypes#/$defs/id-reference], whose id-reference is
    # exactly {@id}. This was NOT safe before 2026-09-24, when two CDIF sites
    # still admitted an inline variable that a collapse would have destroyed.
    'cdi:indexes',
    # Sealed {@id} on cdif:ForeignKey, its only definition. A key in the same
    # document is held as cdif:has_PrimaryKey (or cdif:hasPrimaryKey) on the
    # referenced data, and framing embeds a second copy here.
    'cdif:references_PrimaryKey',
    # 2.0 spellings (D29, D41) of the names above.
    'cdif:refersTo', 'cdif:formatsInstanceVariable', 'cdif:indexes',
    # CDIF Access: an ODRL Offer is described once, usually under a distribution's
    # odrl:hasPolicy, and named by @id from schema:conditionsOfAccess. Framing embeds
    # a second whole copy there, so its unnamed rules keep their _:bN labels (each
    # now occurs twice) and fail the Offer's IRI-only @id. Collapsing is non-lossy
    # here as everywhere: an Offer, or a CreativeWork, described only in
    # schema:conditionsOfAccess has no fuller copy elsewhere and stays inline.
    'schema:conditionsOfAccess',
    # A rule's target is an asset described elsewhere -- for CDIF Access, the
    # distribution that carries the policy -- and framing embeds it whole.
    'odrl:target',
)

# 2.0 gave cdif:references a second use (D04), so it is reference-only on one class
# and an ordinary link elsewhere: an EnumerationDomain may inline its concept
# scheme under it.
# {property: class of the node on which it is reference-only}
# cdif:isDefinedByRepresentedVariable names two links in 2.0: an InstanceVariable's
# own (sealed {@id}, so reference-only) and a data structure component's (the
# variable may be inline, because a structure can define one that exists nowhere
# else). Only the InstanceVariable's is collapsed.
CLASS_REFERENCE_ONLY_KEYS = {
    'cdif:references': 'ForeignKey',
    'cdif:isDefinedByRepresentedVariable': 'InstanceVariable',
}

# Keys the (bare-structure) schema requires as arrays but framing collapses to a
# scalar / single object when there is exactly one value. cdif:name is kept for
# CDIF 1.1 structures; 2.0 names a variable with a single-string schema:name
# (mBB #201), which needs no wrapping.
STRUCTURE_ARRAY_KEYS = ('cdif:name', 'cdif:qualifies', 'cdif:semantic')


def collapse_reference_slots(tree, keys=REFERENCE_ONLY_KEYS):
    """Reduce framing-embedded nodes under reference-only `keys` to a bare
    {@id} -- but only where that is non-lossy: some copy of the same @id that
    survives elsewhere in `tree` carries at least the same properties.
    Otherwise the inline node is kept, so its description reaches the schema.

    The premise that the target "is defined elsewhere" does not always hold. An
    activity's schema:result is very often the ONLY place its output is
    described (name, @type, encodingFormat); collapsing it unconditionally threw
    those triples away before validation, and the record passed while its
    outputs were never checked. A node kept inline here counts as surviving, so
    a later reference-slot copy of the same @id collapses against it, and the
    reference slots inside it are judged the same way. Inline objects without
    @id and plain strings are left untouched. Mutates and returns `tree`."""
    kept = {}        # @id -> key sets of the copies that survive
    queue = []       # (container, index-or-key, node) under a reference slot

    def scan(o):
        if isinstance(o, list):
            for x in o:
                scan(x)
        elif isinstance(o, dict):
            if '@id' in o and len(o) > 1:
                kept.setdefault(o['@id'], []).append(set(o))
            types = o.get('@type')
            types = {_local_name(t) for t in (types if isinstance(types, list) else [types])
                     if isinstance(t, str)}
            for k, v in o.items():
                if k not in keys and CLASS_REFERENCE_ONLY_KEYS.get(k) not in types:
                    scan(v)
                    continue
                slots = ([(v, i, x) for i, x in enumerate(v)]
                         if isinstance(v, list) else [(o, k, v)])
                for container, slot, node in slots:
                    if isinstance(node, dict) and '@id' in node and len(node) > 1:
                        queue.append((container, slot, node))
                    else:
                        scan(node)

    scan(tree)
    while queue:
        container, slot, node = queue.pop(0)
        if any(ks >= set(node) for ks in kept.get(node['@id'], ())):
            container[slot] = {'@id': node['@id']}
        else:
            scan(node)
    return tree


def _is_structure_rooted(doc):
    """True if the raw document's top-level @type names a DDI-CDI data structure."""
    if not isinstance(doc, dict):
        return False
    t = doc.get('@type')
    if isinstance(t, str):
        t = [t]
    if not isinstance(t, list):
        return False
    return any(_local_name(v) in STRUCTURE_ROOT_TYPES for v in t)


def normalize_bare_structure(obj):
    """Recursive normalizations for bare DataStructure documents: wrap
    single-valued STRUCTURE_ARRAY_KEYS into arrays. (Framing-inlined component
    references are collapsed for every doc type by collapse_reference_slots.)"""
    if isinstance(obj, list):
        return [normalize_bare_structure(x) for x in obj]
    if isinstance(obj, dict):
        # A component's cdif:isDefinedByRepresentedVariable may be an InstanceVariable that
        # framing inlined from schema:variableMeasured. There cdif:qualifies is a
        # single objectReference (cdifInstanceVariable), not the component's
        # array, so wrapping it would fail a valid variable.
        t = obj.get('@type')
        is_variable = any(_local_name(v) == 'InstanceVariable'
                          for v in (t if isinstance(t, list) else [t]) if isinstance(v, str))
        out = {}
        for k, v in obj.items():
            v = normalize_bare_structure(v)
            if k in STRUCTURE_ARRAY_KEYS and not isinstance(v, list) and \
                    not (is_variable and k == 'cdif:qualifies'):
                v = [v]
            out[k] = v
        return out
    return obj


def _normalize_structure_subtrees(obj):
    """Apply normalize_bare_structure to every cdi:isStructuredBy value, leaving
    the rest of a Dataset / manifest / data-description document untouched."""
    if isinstance(obj, list):
        return [_normalize_structure_subtrees(x) for x in obj]
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in ('cdif:isStructuredBy', 'cdi:isStructuredBy'):
                out[k] = normalize_bare_structure(v)
            else:
                out[k] = _normalize_structure_subtrees(v)
        return out
    return obj



_CATALOG_RECORD_TOKENS = frozenset({
    'dcat:CatalogRecord',
    'http://www.w3.org/ns/dcat#CatalogRecord',
})


def _is_catalog_record(item):
    """True if the item's schema:additionalType marks it as a catalog record.

    The CDIF schema:subjectOf wrapper is itself @type=schema:Dataset (so the
    Dataset frame matches it), but is distinguished by schema:additionalType
    dcat:CatalogRecord. The main-entity picker uses this to skip the
    catalog-record entity.

    The value may be the compact CURIE 'dcat:CatalogRecord' or the full dcat#
    IRI, as a bare string or an {@id} object -- the IRI-lint normalization emits
    the {@id} form -- singly or in a list. All of these are recognized; matching
    only the compact string let an {@id}-form catalog record through as an
    ordinary candidate."""
    if not isinstance(item, dict):
        return False
    at = item.get('schema:additionalType')
    if at is None:
        return False
    for v in (at if isinstance(at, list) else [at]):
        if isinstance(v, dict):
            v = v.get('@id')
        if isinstance(v, str) and v in _CATALOG_RECORD_TOKENS:
            return True
    return False


def _has_catalog_record_subjectof(item):
    """True if item carries schema:subjectOf whose value is a catalog record.

    This is the CDIF metadata-about-metadata wrapper that marks the described
    resource -- the document's root -- as distinct from a related dataset or a
    schema:hasPart member, neither of which carries it. A bare schema:subjectOf
    is not enough: its value must itself be tagged dcat:CatalogRecord."""
    so = item.get('schema:subjectOf') if isinstance(item, dict) else None
    if so is None:
        return False
    return any(_is_catalog_record(v)
               for v in (so if isinstance(so, list) else [so])
               if isinstance(v, dict))


def _frame_root_types(frame):
    """Return the set of compact @type tokens the frame is rooted on (e.g.
    {'schema:Dataset'} or {'skos:ConceptScheme'}). Used to pick the main entity
    from a framed @graph in a profile-agnostic way."""
    if not isinstance(frame, dict):
        return set()
    t = frame.get('@type')
    if t is None:
        return set()
    if isinstance(t, str):
        t = [t]
    out = set()
    for v in t:
        if not isinstance(v, str):
            continue
        out.add(v)
        # also keep the local name so a full-IRI frame type matches a compact one
        out.add(v.rsplit('/', 1)[-1].rsplit('#', 1)[-1])
    return out


def _type_tokens(item):
    """Set of @type tokens (and their local names) on a framed node."""
    t = item.get('@type') if isinstance(item, dict) else None
    if t is None:
        return set()
    if isinstance(t, str):
        t = [t]
    out = set()
    for v in t:
        if isinstance(v, str):
            out.add(v)
            out.add(v.rsplit('/', 1)[-1].rsplit('#', 1)[-1])
    return out


def _referenced_ids(graph):
    """@ids that appear *inside* some node -- i.e. that something points at.

    Framing hoists any node matching the frame's root type to the top of
    @graph, so a dataset's parts land beside the dataset itself when they
    are Datasets too. The one nothing else points at is the document's
    subject; the rest are its children.
    """
    refs = set()

    def walk(node, owner):
        if isinstance(node, dict):
            got = node.get('@id')
            if isinstance(got, str) and got != owner:
                refs.add(got)
            for key, value in node.items():
                if key != '@id':
                    walk(value, owner)
        elif isinstance(node, list):
            for value in node:
                walk(value, owner)

    for item in graph:
        if isinstance(item, dict):
            owner = item.get('@id')
            walk({k: v for k, v in item.items() if k != '@id'}, owner)
    return refs


def _haspart_member_ids(graph):
    """@ids of nodes that appear as a schema:hasPart member anywhere in the
    graph -- i.e. parts of some other node.

    A part is never the document's main entity, so the picker excludes these.
    Collected across the whole tree (the hasPart may sit on a nested node),
    from both an embedded member (a dict carrying its own @id) and a bare
    {@id} reference."""
    ids = set()

    def collect(value):
        if isinstance(value, dict):
            got = value.get('@id')
            if isinstance(got, str):
                ids.add(got)
        elif isinstance(value, list):
            for v in value:
                collect(v)

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == 'schema:hasPart':
                    collect(value)
                walk(value)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for item in graph:
        walk(item)
    return ids


def pick_main_entity(graph, frame):
    """Choose the document's main entity from a framed @graph.

    Profile-agnostic: skip catalog records and schema:hasPart members, prefer
    the node carrying schema:subjectOf (its catalog record), then a node
    nothing else references (the root of a hasPart tree), then one with
    schema:distribution, then one with schema:url, then one whose @type matches
    the frame's root type, then the first remaining node.

    A schema:hasPart member is excluded first because it is a child of some
    other node, never the subject. Without this, a record whose root and one of
    its parts are both schema:Dataset can validate the part: framing hoists both
    to the @graph, and a part that sorts first and carries a schema:url wins the
    url test below (CDIF-validation issue #20). schema:subjectOf then names the
    root positively, since the catalog record's schema:about back-reference
    keeps the root from looking "unreferenced".

    The unreferenced-node check still matters for packages whose parts carry the
    distributions -- a set of independently accessible resources where the
    aggregate has no single download -- so the aggregate is not lost to its own
    first part on the schema:distribution test.
    """
    candidates = [it for it in graph
                  if isinstance(it, dict) and not _is_catalog_record(it)]
    # A schema:hasPart member is a child, never the main entity. Drop parts up
    # front so a part that happens to carry a distribution or url (and sorts
    # before the aggregate in the framed @graph) can't be chosen over the
    # resource that contains it. Guarded: never empty the candidate set.
    part_ids = _haspart_member_ids(graph)
    if part_ids:
        non_parts = [it for it in candidates if it.get('@id') not in part_ids]
        if non_parts:
            candidates = non_parts
    # The described resource carries schema:subjectOf whose value is its catalog
    # record (schema:additionalType dcat:CatalogRecord); a related dataset or a
    # part does not. Prefer it -- this is the root even when the catalog record's
    # schema:about back-reference makes it look "referenced" below. Guarded: only
    # narrows when such a node exists.
    subj = [it for it in candidates if _has_catalog_record_subjectof(it)]
    if subj:
        candidates = subj
    if len(candidates) > 1:
        referenced = _referenced_ids(graph)
        roots = [it for it in candidates
                 if it.get('@id') not in referenced]
        if roots:
            candidates = roots
    if not candidates:
        return None
    # Dataset-rooted profiles: the main dataset is the one carrying a
    # distribution, then one with a url (a bare related Dataset has neither).
    for it in candidates:
        if it.get('schema:distribution') is not None:
            return it
    for it in candidates:
        if it.get('schema:url') is not None:
            return it
    # Fallback (e.g. SKOS ConceptScheme, which has neither): match the frame root.
    root_types = _frame_root_types(frame)
    if root_types:
        for it in candidates:
            if _type_tokens(it) & root_types:
                return it
    return candidates[0]


def _content_signature(x):
    """Canonical JSON of x with blank-node @ids (_:bN) normalized away, so two
    nodes that differ only by their framing-assigned blank-node identifier compare
    equal. Non-blank @ids are kept, so genuinely distinct references never match."""
    def norm(v):
        if isinstance(v, dict):
            return {k: (None if k == '@id' and isinstance(val, str) and val.startswith('_:')
                        else norm(val))
                    for k, val in sorted(v.items())}
        if isinstance(v, list):
            return [norm(i) for i in v]
        return v
    return json.dumps(norm(x), sort_keys=True, ensure_ascii=False)


def _dedupe_framing_dupes(items):
    """Drop later dict items whose content signature (ignoring blank-node @ids)
    duplicates an earlier one -- an @embed:@always framing artifact where the same
    node is emitted more than once with distinct _:bN ids (e.g. a schema:identifier
    duplicated on a publisher). Scalars and distinct nodes are left untouched."""
    seen = set()
    out = []
    for item in items:
        if isinstance(item, dict):
            sig = _content_signature(item)
            if sig in seen:
                continue
            seen.add(sig)
        out.append(item)
    return out


def remove_nulls_and_normalize(obj, parent_key=None):
    """
    Post-process the framed output to match schema expectations:
    1. Remove null values (framing adds null for missing optional properties)
    2. Rename unprefixed terms to prefixed versions
    3. Wrap single values in arrays where the schema expects arrays
    4. Convert bare @id references to strings for identifier fields
    5. Drop framing-produced duplicate nodes (same content, distinct blank @ids)
    """
    if isinstance(obj, list):
        # Filter out None values, process remaining items, then drop framing dupes
        items = [remove_nulls_and_normalize(item, parent_key) for item in obj if item is not None]
        return _dedupe_framing_dupes(items)

    if isinstance(obj, dict):
        result = {}

        for key, value in obj.items():
            # Skip null values
            if value is None:
                continue

            # Skip @context - pass through unchanged
            if key == '@context':
                result[key] = value
                continue

            # Rename key if needed
            new_key = TERM_MAPPINGS.get(key, key)

            # Process value recursively
            new_value = remove_nulls_and_normalize(value, parent_key=new_key)

            # Skip if value became None or empty after processing
            if new_value is None:
                continue

            # Normalize @type to array throughout the entire document
            # (framing compacts single-element arrays to strings)
            if new_key == '@type' and isinstance(new_value, str):
                new_value = [new_value]

            # Re-expand compacted cdif: IRI *values* (e.g. conformsTo profile URIs
            # like cdif:data_description/1.1) back to the full https://w3id.org/cdif/
            # form the schemas' const/contains constraints require. Framing compacts
            # these when the source document declares a cdif: prefix in its @context.
            # Only @id values are touched; cdif:-prefixed property *keys*
            # (cdif:hasPhysicalMapping, ...) are left compact as the schema expects.
            if new_key == '@id' and isinstance(new_value, str) and new_value.startswith('cdif:'):
                new_value = 'https://w3id.org/cdif/' + new_value[len('cdif:'):]

            # Convert bare @id references to strings for identifier fields
            if new_key == 'schema:identifier' and is_bare_id_reference(new_value):
                new_value = new_value['@id']

            # Wrap in array if schema expects array and value is not already an array
            if new_key in ARRAY_PROPERTIES and not isinstance(new_value, list):
                new_value = [new_value]

            result[new_key] = new_value

        # Context-aware wrapping based on @type of current node
        obj_type = result.get('@type', '')
        type_list = obj_type if isinstance(obj_type, list) else ([obj_type] if obj_type else [])

        # cdif:displayLabel is an array wherever a schema constrains it: on a Category,
        # a RepresentedVariable, a UnitType, a TextMapping and, since mBB #152 (CDIF
        # 2.0), on the SubstantiveValueDomain and SentinelValueDomain too, whose labels
        # were plain strings in 1.1 and were exempted here until 2026-12-04 (mBB review
        # V8). Framing collapses a one-element array to a scalar, which is how ["Jan"]
        # on a cdi:Category became "Jan" and failed a schema the source document
        # satisfied. Since mBB #201 an item may also be a language-tagged value
        # ({"@value", "@language"}); a lone one frames to a bare object, which is
        # wrapped here like a lone string.
        if 'cdif:displayLabel' in result and not isinstance(result['cdif:displayLabel'], list):
            result['cdif:displayLabel'] = [result['cdif:displayLabel']]

        # schema:propertyID: array inside variableMeasured and additionalProperty items,
        # string on plain Identifier PropertyValues (e.g. inside schema:identifier)
        pid_array_context = (parent_key in ('schema:variableMeasured', 'schema:additionalProperty') or
                             'cdi:InstanceVariable' in type_list)
        if pid_array_context:
            pid = result.get('schema:propertyID')
            if pid is not None and not isinstance(pid, list):
                result['schema:propertyID'] = [pid]

        # schema:measurementTechnique: array on Dataset (root), scalar inside variableMeasured
        if 'schema:Dataset' in type_list:
            mt = result.get('schema:measurementTechnique')
            if mt is not None and not isinstance(mt, list):
                result['schema:measurementTechnique'] = [mt]
        # schema:creator is a JSON-LD @list object OR a plain array at every site
        # that constrains it (the dataset, in 7 resolved schemas), so it cannot go
        # in ARRAY_PROPERTIES, which would wrap the @list form too. Framing
        # collapses a one-creator array to a bare agent, which is how 12 XAS
        # release examples, correct on disk, failed here (mBB review V1).
        # A codelist or concept scheme (skos:ConceptScheme) takes the same two
        # forms since mBB #207 (2026-12-14); it accepted a bare agent until then.
        if 'schema:Dataset' in type_list or 'skos:ConceptScheme' in type_list:
            cr = result.get('schema:creator')
            if cr is not None and not isinstance(cr, list) and not (isinstance(cr, dict) and '@list' in cr):
                result['schema:creator'] = [cr]

        # schema:about: array on manifest archive/part nodes (a part pointing at
        # the part it documents), but a single {@id} inside a schema:subjectOf
        # catalog record (the back-reference to the described resource). Framing
        # embeds the referenced node and collapses the single-item array, so wrap
        # it back -- except inside schema:subjectOf, where the schema types it as
        # a single object. Keyed on parent_key (not the catalog-record marker,
        # whose schema:additionalType form varies: 'dcat:CatalogRecord' vs
        # {'@id': 'dcat:CatalogRecord'}).
        # ...and not on a DefinedTerm. The XAS profile identifies the absorption
        # edge and target element with a keywords `contains` whose schema:about
        # is a const STRING ("element.edge" / "element.symbol"); wrapping it made
        # every XAS record miss both, so the profile's two defining terms went
        # unrecognised. No CDIF schema wants an array here -- the ones that do
        # (profile-manifest's hasPart items, CDIF-graph's MediaObject) are never
        # DefinedTerms.
        if parent_key != 'schema:subjectOf' and 'schema:DefinedTerm' not in type_list:
            about = result.get('schema:about')
            if about is not None and not isinstance(about, list):
                result['schema:about'] = [about]

        # schema:encodingFormat: an array of strings at EVERY site in CDIF 2.0 since
        # 2026-12-14 (the mBB name/label/vocabulary decisions): a DataDownload, a
        # MediaObject, a manifest part, and now a related link's EntryPoint target
        # and an OpenAPI content item, which were strings until then. Framing
        # collapses a one-element array to a scalar, so restore it wherever the
        # property appears. CDIF 1.1 still types the last two as a string;
        # frame_cdif puts the string back for a record that declares only 1.x
        # profiles (restore_cdif_1_scalars). It is done there because the
        # version is a property of the record, which this function cannot see.
        ef = result.get('schema:encodingFormat')
        if ef is not None and not isinstance(ef, list):
            result['schema:encodingFormat'] = [ef]

        # schema:contributor / schema:participant inside Role: unwrap a single-element
        # array to the bare value. Both are in ARRAY_PROPERTIES (a dataset's contributors,
        # an activity's participants), but inside a Role each holds the one agent in that
        # role -- schema.org's Role pattern repeats the property the Role sits under.
        if 'schema:Role' in type_list:
            for k in ('schema:contributor', 'schema:participant'):
                inner = result.get(k)
                if isinstance(inner, list) and len(inner) == 1:
                    result[k] = inner[0]

        # schema:alternateName: an array of strings at every CDIF 2.0 site since
        # 2026-12-14 (mBB #202), a Person and an Organization included. It was an
        # array only on a variable, a place, an instrument and an instrument's
        # components until then; restore_cdif_1_scalars keeps that for CDIF 1.1.
        alt = result.get('schema:alternateName')
        if alt is not None and not isinstance(alt, list):
            result['schema:alternateName'] = [alt]

        # schema:identifier: single object/string on Person/Organization agents
        # (the schema types it anyOf[Identifier, string], not an array). Framing --
        # especially after deduping a framing-duplicated identifier node -- can
        # leave a single-element array; unwrap it to match the agent schema.
        if 'schema:Organization' in type_list or 'schema:Person' in type_list:
            ident = result.get('schema:identifier')
            if isinstance(ident, list) and len(ident) == 1:
                result['schema:identifier'] = ident[0]

        # ...but an array on an instrument, where the schema pins
        # schema:instrument/items/properties/schema:identifier to type: array
        # ("Formal identifier(s)" -- a device can carry a PID, a serial number
        # and an inventory number at once). schema:identifier cannot go in
        # ARRAY_PROPERTIES, which is keyed on name alone, because the agent case
        # directly above needs the opposite; so key off the parent property.
        # Sub-parts in schema:hasPart are anyOf, not array, and parent_key is
        # 'schema:hasPart' there, so this correctly leaves them alone.
        if parent_key == 'schema:instrument':
            ident = result.get('schema:identifier')
            if ident is not None and not isinstance(ident, list):
                result['schema:identifier'] = [ident]

        return result

    return obj


def frame_cdif_document(doc_path, frame_path=None):
    """Frame a CDIF JSON-LD document using the three-step expand/frame/compact approach."""
    print(f"Loading document: {doc_path}")
    with open(doc_path, 'r', encoding='utf-8') as f:
        doc = json.load(f)

    # Load custom frame if provided, otherwise use minimal frame template
    frame = None
    if frame_path:
        print(f"Loading frame: {frame_path}")
        with open(frame_path, 'r', encoding='utf-8') as f:
            frame = json.load(f)

    return frame_cdif(doc, frame, verbose=True)


# Canonical prefix for each CDIF-standard namespace IRI. A record may alias any
# of these under a different prefix (e.g. `dct` instead of `dcterms` for Dublin
# Core Terms, or `sdo` for schema.org). The framed-tree JSON Schemas and the
# conformsTo extraction in ConformanceValidate match LITERAL prefixed keys, so an
# alias like `dct:conformsTo` reads as a missing `dcterms:conformsTo` even though
# the RDF is identical -- and SHACL, which works on expanded IRIs, passes it,
# making the mismatch look like absent data. canonicalize_cdif_prefixes() rewrites
# such aliases to the canonical prefix up front so the pipeline is agnostic to
# which alias the source used. This map mirrors the prefixes declared in
# CDIF-frame-2026.jsonld / CDIF-context-2026.jsonld. Keys are EXACT IRIs: an
# `https://schema.org/` (note https) is a DIFFERENT namespace than the canonical
# `http://schema.org/` and is intentionally left for the SOSO namespace-variant
# lint, not silently rewritten here. Extension prefixes the map does not list
# (cr:, rai:, wd:, ...) pass through untouched.
CANONICAL_PREFIX_BY_IRI = {
    "http://schema.org/": "schema",
    "http://purl.org/dc/terms/": "dcterms",
    "http://www.w3.org/ns/dcat#": "dcat",
    "http://www.w3.org/ns/prov#": "prov",
    "http://www.w3.org/ns/dqv#": "dqv",
    "http://www.opengis.net/ont/geosparql#": "geosparql",
    "http://www.opengis.net/ont/sf#": "sf",
    "http://spdx.org/rdf/terms#": "spdx",
    "http://www.w3.org/2006/time#": "time",
    "http://www.w3.org/2004/02/skos/core#": "skos",
    "http://ddialliance.org/Specification/DDI-CDI/1.1/RDF/": "cdi",
    "https://w3id.org/cdif/": "cdif",
    "http://www.w3.org/ns/csvw#": "csvw",
    "https://w3id.org/cdif/xas/": "xas",
    "https://manual.nexusformat.org/classes/": "nxs",
    "https://ada.astromat.org/metadata/": "ada",
}


def canonicalize_cdif_prefixes(doc):
    """Return `doc` with CDIF-standard namespace aliases rewritten to their
    canonical prefixes (see CANONICAL_PREFIX_BY_IRI), so a record that used e.g.
    `dct:` where the schemas expect `dcterms:` validates identically.

    Rewrites prefixed object KEYS and the CURIE values of `@type` and `@id`;
    full-IRI values (`{"@id": "https://..."}`) and literal strings are left
    alone. The top-level `@context` is updated so the canonical prefix maps the
    namespace and the redundant alias is dropped. Only an inline dict top-level
    `@context` is introspected; a remote/list context, or a nested `@context`,
    is left unchanged. The input document is not modified.
    """
    if not isinstance(doc, dict):
        return doc
    ctx = doc.get("@context")
    if not isinstance(ctx, dict):
        return doc

    rename = {}
    for alias, iri in ctx.items():
        if isinstance(alias, str) and not alias.startswith("@") and isinstance(iri, str):
            canon = CANONICAL_PREFIX_BY_IRI.get(iri)
            if canon is not None and alias != canon:
                rename[alias] = canon
    if not rename:
        return doc

    def swap(curie):
        if isinstance(curie, str):
            prefix, sep, rest = curie.partition(":")
            if sep and prefix in rename:
                return f"{rename[prefix]}:{rest}"
        return curie

    def fix_ctx(c):
        c = dict(c)
        for alias, canon in rename.items():
            iri = c.pop(alias, None)
            if iri is not None:
                c.setdefault(canon, iri)
        return c

    def walk(node, is_root=False):
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                key = k if (isinstance(k, str) and k.startswith("@")) else swap(k)
                if k == "@context":
                    out[key] = fix_ctx(v) if (is_root and isinstance(v, dict)) else v
                elif k == "@type":
                    out[key] = [swap(x) for x in v] if isinstance(v, list) else swap(v)
                elif k == "@id":
                    out[key] = swap(v)
                else:
                    out[key] = walk(v)
            return out
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    return walk(doc, is_root=True)


# JSON-LD 1.1 gen-delim characters: a simple term can serve as a prefix only when
# its IRI ends in one of these (JSON-LD 1.1, 4.1.2 "Compact IRIs").
GEN_DELIMS = (':', '/', '?', '#', '[', ']', '@')


def declares_only_cdif_1(*docs):
    """True when the record declares CDIF conformance and every CDIF profile it
    declares is a 1.x version.

    A record that declares a 2.x profile is a 2.0 record whatever else it lists:
    a domain profile built on 2.0 keeps its own version number (xasCore/1.2,
    niaid/1.0) and is always declared beside core/2.0. A record that declares
    nothing is treated as current, so this is False for it."""
    majors = set()
    for d in docs:
        if not isinstance(d, dict):
            continue
        for uri in _declared_conformance(d):
            if uri.startswith(CDIF_URI_PREFIX):
                majors.add(uri.rstrip('/').rsplit('/', 1)[-1].split('.', 1)[0])
    return bool(majors) and majors == {'1'}


# One value in CDIF 1.1 at every site, an array in CDIF 2.0 (mBB #202).
CDIF_1_SCALARS = ('schema:serviceType', 'oa:motivatedBy', 'schema:statType')


def restore_cdif_1_scalars(obj, parent_key=None):
    """Put back the single values CDIF 1.1 types where CDIF 2.0 has an array.

    remove_nulls_and_normalize wraps these properties in arrays everywhere,
    which is what CDIF 2.0 wants. For a 1.1 record a one-element array goes
    back to the bare value:
    - CDIF_1_SCALARS, at every site;
    - schema:encodingFormat, except on a file -- a DataDownload, a MediaObject
      or a schema:hasPart item. That leaves an EntryPoint (a related link's
      target) and an OpenAPI content item, which 1.1 types as a string;
    - schema:alternateName, except on a variable, a place, an instrument and an
      instrument's schema:hasPart components (typed schema:Thing, which
      separates them from a manifest's parts). That leaves a Person and an
      Organization, which 1.1 types as a string."""
    if isinstance(obj, list):
        return [restore_cdif_1_scalars(x, parent_key) for x in obj]
    if not isinstance(obj, dict):
        return obj
    out = {k: (v if k == '@context' else restore_cdif_1_scalars(v, k))
           for k, v in obj.items()}
    obj_type = out.get('@type', '')
    type_list = obj_type if isinstance(obj_type, list) else ([obj_type] if obj_type else [])

    def unwrap(key):
        value = out.get(key)
        if isinstance(value, list) and len(value) == 1:
            out[key] = value[0]

    for key in CDIF_1_SCALARS:
        unwrap(key)
    is_file = ('schema:DataDownload' in type_list or 'schema:MediaObject' in type_list
               or parent_key == 'schema:hasPart' and 'schema:EntryPoint' not in type_list)
    if not is_file:
        unwrap('schema:encodingFormat')
    is_var_or_place = ('cdi:InstanceVariable' in type_list or
                       'schema:PropertyValue' in type_list and parent_key == 'schema:variableMeasured' or
                       'schema:Place' in type_list)
    is_instrument_or_part = (parent_key == 'schema:instrument' or
                             parent_key == 'schema:hasPart' and 'schema:Thing' in type_list)
    if not (is_var_or_place or is_instrument_or_part):
        unwrap('schema:alternateName')
    return out


def frame_cdif(doc, frame=None, verbose=False):
    """Frame an in-memory CDIF JSON-LD document and normalize it into the form
    the StructuredSchemas validate against. `frame` is a frame object, or None
    for FRAME_TEMPLATE compacted with OUTPUT_CONTEXT. Works on copies, so the
    caller's document and frame are not modified. ConformanceValidate.py frames
    through this function too, so both tools validate the same normalized form.
    """
    doc = copy.deepcopy(doc)
    # Normalize namespace aliases to the canonical CDIF prefixes (e.g. dct: ->
    # dcterms:) before framing, so the compacted output uses the prefixes the
    # StructuredSchemas require as literal keys regardless of the source's aliases.
    doc = canonicalize_cdif_prefixes(doc)
    custom_frame = frame is not None
    frame = copy.deepcopy(frame) if custom_frame else FRAME_TEMPLATE
    say = print if verbose else (lambda *a, **k: None)

    # Merge contexts bidirectionally so both expansion and compaction work with
    # all prefixes from either source:
    # 1. Frame prefixes -> document context: prefixed terms in the document
    #    expand to full IRIs even if the document's own context is incomplete.
    # 2. Document prefixes -> frame context: domain-specific prefixes (ada:, xas:,
    #    skos:, ...) compact correctly without requiring every prefix in the frame.
    if custom_frame and isinstance(frame, dict) and '@context' in frame:
        doc_ctx = doc.get('@context', {})
        if isinstance(doc_ctx, dict):
            frame_ctx = frame['@context']
            for k, v in frame_ctx.items():
                if isinstance(v, str) and k not in doc_ctx:
                    doc_ctx[k] = v
            doc['@context'] = doc_ctx
            # Prefixes only. A term alias ("prefLabel": "skos:prefLabel") copied
            # into the frame context makes compaction write the alias instead of
            # the CURIE the StructuredSchemas require, so a document that is
            # perfectly valid JSON-LD fails on every aliased property. JSON-LD 1.1
            # (4.1.2) lets a simple term act as a prefix only when its IRI ends in
            # a gen-delim character, so that is the test.
            for k, v in doc_ctx.items():
                if isinstance(v, str) and k not in frame_ctx and v.endswith(GEN_DELIMS):
                    frame_ctx[k] = v

    # Step 1: Expand the document (resolves all prefixes to full IRIs)
    say("Expanding document...")
    expanded = jsonld.expand(doc)

    # Step 2: Frame the document
    say("Framing document...")
    framed = jsonld.frame(expanded, frame)

    # Step 3: Compact with our desired output context (if using template frame)
    if not custom_frame:
        say("Compacting with output context...")
        framed = jsonld.compact(framed, OUTPUT_CONTEXT)

    # Step 4: Extract the main entity from @graph if present
    result = framed
    if '@graph' in framed and isinstance(framed['@graph'], list):
        entity = pick_main_entity(framed['@graph'], frame)
        if entity:
            result = {'@context': framed.get('@context'), **entity}

    # Step 5: Post-process to remove nulls, normalize terms and array properties
    say("Post-processing output...")
    result = remove_nulls_and_normalize(result)

    # Step 5b: a CDIF 1.1 record keeps the single values 1.1 types (a service
    # type, a link target's encoding format, a person's alternate name, ...).
    # Read the declaration from the source document as well as the framed tree,
    # because framing can drop schema:subjectOf.
    if declares_only_cdif_1(doc, result):
        result = restore_cdif_1_scalars(result)

    # Originally gated on a structure-rooted document, because the same keys are
    # typed differently on Dataset / manifest / data-description docs. That held
    # only while the profile frames were dropping cdi:isStructuredBy from
    # dataset-rooted documents, so the grammar never appeared in one. With the
    # frames fixed it does, and inside it cdif:qualifies is type: array on an
    # AttributeComponent exactly as in a bare structure, while compaction still
    # flattens the single-valued case.
    # Step 6: For bare DataStructure documents only, apply structure-specific
    # normalizations (reference collapse + array wrapping) that must NOT run on
    # Dataset / manifest / data-description docs (same keys, different types).
    if _is_structure_rooted(doc):
        result = normalize_bare_structure(result)
    else:
        result = _normalize_structure_subtrees(result)

    # Step 7: collapse framing-embedded copies in reference-only slots back to a
    # bare {@id} where the node's description survives elsewhere. Last, so the
    # "survives elsewhere" test sees the document exactly as it will be validated.
    result = collapse_reference_slots(result)

    # Step 8: drop blank-node @ids that identify nothing.
    result = prune_unreferenced_blank_ids(result)

    return result


def prune_unreferenced_blank_ids(doc):
    """Remove each blank-node @id (_:...) that occurs only once in the document.

    Framing labels every node, so a node the source left anonymous comes out with
    an @id such as "_:b22". A schema rule that an object must carry @id -- the core
    prov:used item, for one -- then passes for every inline entity, identified or
    not. A label used once links nothing, so removing it changes no triple. pyld
    already prunes labels used once, but it counts over the whole framed @graph:
    when a second top-level match (a catalog record whose schema:about points back
    at the dataset) embeds the dataset again, every label in it occurs twice and is
    kept, and after pick_main_entity each occurs once. Labels that occur more than
    once in the validated document are references and are kept.
    """
    counts = collections.Counter()

    def count(node):
        if isinstance(node, dict):
            v = node.get('@id')
            if isinstance(v, str) and v.startswith('_:'):
                counts[v] += 1
            for x in node.values():
                count(x)
        elif isinstance(node, list):
            for x in node:
                count(x)

    def prune(node):
        if isinstance(node, dict):
            return {k: prune(v) for k, v in node.items()
                    if not (k == '@id' and isinstance(v, str)
                            and v.startswith('_:') and counts[v] == 1)}
        if isinstance(node, list):
            return [prune(x) for x in node]
        return node

    count(doc)
    return prune(doc)


# Files the schema globs match but which are not schemas. conformance-schema-map
# .json contains "schema" in its name, so '*schema*.json' matched it and counted
# it as a candidate: a directory holding ONE real schema plus the map looked
# ambiguous and auto-detection refused a schema it should have found.
NOT_A_SCHEMA = frozenset({'conformance-schema-map.json'})


def _auto_default(patterns, label):
    """Return the single file in SCRIPT_DIR matching any of the glob patterns,
    or None if there is not exactly one (caller then requires an explicit arg)."""
    hits = []
    seen = set()
    for pat in patterns:
        for p in sorted(SCRIPT_DIR.glob(pat)):
            if p.name in NOT_A_SCHEMA:
                continue
            if p.name not in seen:
                seen.add(p.name)
                hits.append(p)
    if len(hits) == 1:
        return str(hits[0])
    return None


FRAME_PATTERNS = ['*-frame.jsonld', '*frame*.jsonld']

# A release repo ships exactly one schema, so _auto_default resolves it and the
# selection below never runs. A MIRROR of the validation tools ships several
# (discovery, data_description, complete), and there _auto_default correctly
# refuses to guess -- leaving no schema at all, which is why cdif-umlmodel's
# examples failed under every copy of this script and its sync regression gate
# could prove nothing: with no baseline pass, nothing could regress.
#
# conformance-schema-map.json already states which schema serves which profile;
# it was written for ConformanceValidate and nothing here read it. When several
# schemas sit beside this script, the record's own declared conformance picks
# one.
CONFORMANCE_MAP_NAME = 'conformance-schema-map.json'

# Most inclusive first. A record declaring discovery + data_description + more
# is validated against the composite that subsumes them, not against whichever
# subset schema happened to sort first. Validating a complete record against the
# discovery schema would pass while checking a fraction of it.
SCHEMA_PRECEDENCE = ('complete', 'data_description', 'datadescription', 'discovery')


def _schema_from_conformance(input_path):
    """A schema beside this script chosen by the input's declared conformance.

    Returns None when the map is absent, the record declares nothing, or no
    declared profile maps to a schema that exists here -- the caller then still
    reports that an explicit --schema is needed.
    """
    map_path = SCRIPT_DIR / CONFORMANCE_MAP_NAME
    if not map_path.exists():
        return None
    try:
        with open(map_path, 'r', encoding='utf-8') as f:
            mapping = json.load(f)
        with open(input_path, 'r', encoding='utf-8') as f:
            doc = json.load(f)
    except Exception:
        return None
    # _declared_conformance is defined further down and takes the parsed doc.
    declared = _declared_conformance(doc) if isinstance(doc, dict) else set()
    if not declared:
        return None

    # Normalize as the map's own comment promises: trailing slash and the
    # datadescription / data_description spellings are not significant.
    def norm(u):
        return u.rstrip('/').replace('datadescription', 'data_description')

    by_uri = {norm(k): v for k, v in mapping.items()
              if isinstance(v, dict) and v.get('schema')}
    candidates = []
    for uri in sorted(declared):
        entry = by_uri.get(norm(uri))
        if not entry:
            continue
        p = SCRIPT_DIR / entry['schema']
        if p.exists() and p not in candidates:
            candidates.append(p)
    if not candidates:
        return None
    if len(candidates) > 1:
        def rank(p):
            low = p.name.lower()
            for i, token in enumerate(SCHEMA_PRECEDENCE):
                if token in low:
                    return i
            return len(SCHEMA_PRECEDENCE)
        candidates.sort(key=rank)
    print(f"Selected schema from declared conformance: {candidates[0].name}",
          file=sys.stderr)
    return str(candidates[0])


def _local_name(token):
    """Local name of a type token: strip after the last '/', '#' or ':'.
    'schema:Dataset' -> 'Dataset'; 'cdi:WideDataStructure' -> 'WideDataStructure';
    'http://schema.org/Dataset' -> 'Dataset'. Lets a compact frame root match a
    full-IRI document root and vice versa."""
    if not isinstance(token, str):
        return None
    for sep in ('/', '#', ':'):
        token = token.rsplit(sep, 1)[-1]
    return token


def _root_type_names(json_path):
    """Set of local @type names on a JSON(-LD) file's top-level node."""
    try:
        with open(json_path, 'r', encoding='utf-8') as f:
            d = json.load(f)
    except Exception:
        return set()
    t = d.get('@type') if isinstance(d, dict) else None
    if t is None:
        return set()
    if isinstance(t, str):
        t = [t]
    return {n for n in (_local_name(v) for v in t) if n}


def _auto_frames():
    """All frame files beside this script (deduped, sorted)."""
    hits, seen = [], set()
    for pat in FRAME_PATTERNS:
        for p in sorted(SCRIPT_DIR.glob(pat)):
            if p.name not in seen:
                seen.add(p.name)
                hits.append(p)
    return hits


def _select_frame(input_path):
    """Pick the frame beside this script for the given input document.

    Zero frames -> None (caller falls back to the minimal Dataset template).
    One frame  -> that frame (unchanged single-frame behaviour, no matching).
    Many frames -> the frame whose root @type best matches the document's root
    @type (by local name). A profile can thus ship a second, differently-rooted
    frame (e.g. a bare-structure frame alongside the Dataset frame) and have the
    right one chosen per input. If no frame's root matches, return None so the
    Dataset template default applies."""
    frames = _auto_frames()
    if not frames:
        return None
    if len(frames) == 1:
        return str(frames[0])
    doc_roots = _root_type_names(input_path)
    best, best_score = None, 0
    for fr in frames:
        score = len(doc_roots & _root_type_names(fr))
        if score > best_score:
            best, best_score = fr, score
    return str(best) if best is not None else None


def _load_detect_conformance():
    """Best-effort import of detect_conformance + apply_conformance from the CDIF
    validation repo. The release-repo copies of this script do not ship those
    modules, so this returns (None, None) there and --conformance becomes a no-op.
    Looks beside the script, one and two levels up (tools/ -> validation/), the
    CDIF_VALIDATION_DIR env var, and finally PYTHONPATH."""
    import os
    cands = []
    env = os.environ.get('CDIF_VALIDATION_DIR')
    if env:
        cands.append(Path(env))
    cands += [SCRIPT_DIR, SCRIPT_DIR.parent, SCRIPT_DIR.parent.parent]
    # A release-repo copy sits at its repo root, with the validation repo
    # checked out as a sibling, so look for CDIF/validation/ from one and two
    # levels up as well. Without this the check silently no-ops in exactly the
    # repos whose examples it is meant to check.
    cands += [SCRIPT_DIR.parent / 'validation',
              SCRIPT_DIR.parent.parent / 'validation']
    for c in cands:
        if c and (c / 'detect_conformance.py').is_file():
            if str(c) not in sys.path:
                sys.path.insert(0, str(c))
            break
    try:
        from detect_conformance import apply_conformance
        try:  # new name (stage-1 engine); fall back to the deprecated alias
            from detect_conformance import detect_cdif_conformance as detect_conformance
        except ImportError:
            from detect_conformance import detect_conformance
        return detect_conformance, apply_conformance
    except Exception:
        return None, None


def detect_and_apply_conformance(framed, source_doc=None):
    """Detect the CDIF profiles the record conforms to (from its content) and
    rewrite schema:subjectOf/dcterms:conformsTo on `framed` to declare them,
    preserving any non-CDIF (domain) profile claims. Returns the list of detected
    URIs, or None if detect_conformance is unavailable.

    Detection reads `source_doc` -- the document as authored -- not the framed
    result. Framing drops evidence below schema:distribution, so detecting from
    it omits profiles the record genuinely satisfies (data_structure is the one
    that bites), and this function PERSISTS its answer: a narrowed conformsTo
    would be written into the output file. The rewrite still targets `framed`,
    since that is what gets serialized."""
    detect_fn, apply_fn = _load_detect_conformance()
    if detect_fn is None:
        return None
    uris = detect_fn(source_doc if source_doc is not None else framed)
    apply_fn(framed, uris)
    return uris


# Mirrors detect_conformance.CDIF_BASE: the profile space CDIF manages. Claims
# outside it (a project or domain profile) are the record's own business, and
# apply_conformance preserves them, so they are never reported as inconsistent.
CDIF_URI_PREFIX = "https://w3id.org/cdif/"


def _declared_conformance(doc):
    """The dcterms:conformsTo URIs the record declares on schema:subjectOf.

    Tolerates subjectOf being a dict or a list, and each conformsTo entry being
    either {"@id": uri} or a plain string."""
    subj = doc.get("schema:subjectOf")
    if isinstance(subj, dict):
        subj = [subj]
    if not isinstance(subj, list):
        return set()
    out = set()
    for s in subj:
        if not isinstance(s, dict):
            continue
        claims = s.get("dcterms:conformsTo")
        if isinstance(claims, (dict, str)):
            claims = [claims]
        for entry in (claims or []):
            if isinstance(entry, dict):
                entry = entry.get("@id")
            if isinstance(entry, str):
                out.add(entry)
    return out


def check_conformance_consistency(framed, source_doc=None):
    """Compare what the record CLAIMS to conform to against what its content
    actually supports, per detect_conformance.

    Returns None when detect_conformance is unavailable -- the release-repo
    copies of this script do not ship it, so the check degrades to a no-op
    there rather than failing.

    Both halves are read from `source_doc` (the document as authored) when one
    is given. Framing is lossy in both directions: it can drop schema:subjectOf
    outright, so the declaration would read as "declares nothing"; and evidence
    below schema:distribution does not survive it, so detection under-reports
    and a correct record looks like it is over-claiming."""
    detect_fn, _ = _load_detect_conformance()
    if detect_fn is None:
        return None
    # Only profiles the registry can actually produce are comparable. Declaring
    # one it has no rule for (codelist, complexCitation, ...) would otherwise
    # look like an over-claim every single time.
    try:
        from detect_conformance import CONFORMANCE_CLASSES, current_uri
        detectable = {c["uri"] for c in CONFORMANCE_CLASSES}
    except Exception:
        detectable = None
        current_uri = lambda u: u  # noqa: E731
    subject = source_doc if source_doc is not None else framed
    detected = {u for u in (detect_fn(subject) or [])
                if u.startswith(CDIF_URI_PREFIX)}
    declared_all = _declared_conformance(subject)
    declared_raw = {u for u in declared_all if u.startswith(CDIF_URI_PREFIX)}
    # By class: a replaced version (core/1.1) claims the class now at core/2.0.
    declared = {current_uri(u) for u in declared_raw}
    comparable = declared if detectable is None else (declared & detectable)
    return {
        'declared': sorted(declared_raw),
        'detected': sorted(detected),
        'overclaimed': sorted(comparable - detected),
        'undeclared': sorted(detected - declared),
        'other': sorted(declared_all - declared_raw),
        'unchecked': sorted(declared - comparable),
        'outdated': sorted(u for u in declared_raw if current_uri(u) != u.rstrip("/")),
        'lost_in_framing': bool(declared_raw and not _declared_conformance(framed)),
    }


def report_conformance_consistency(report):
    """Print the declared-vs-detected comparison. Returns True when they agree."""
    print()
    print("Checking declared conformsTo against detected conformance...")
    if report['lost_in_framing']:
        print("  NOTE: the source declares conformsTo but framing dropped "
              "schema:subjectOf, so the declaration was read from the source "
              "document. The framed output declares nothing.")
    if not report['declared'] and not report['detected']:
        print("  No CDIF conformsTo declared and none detected.")
    for uri in report['overclaimed']:
        print("  DECLARED BUT NOT DETECTED: %s" % uri)
    for uri in report['undeclared']:
        print("  DETECTED BUT NOT DECLARED: %s" % uri)
    for uri in report.get('unchecked') or []:
        print("  not checked (no detection rule): %s" % uri)
    for uri in report['other']:
        print("  (outside the CDIF profile space, not checked: %s)" % uri)
    agree = not report['overclaimed'] and not report['undeclared']
    if agree and report['declared']:
        n = len(report['declared']) - len(report.get('unchecked') or [])
        print("  Conformance CONSISTENT: %d declared CDIF profile(s) match the "
              "detected conformance." % n)
    elif report['overclaimed']:
        print("  Conformance FAILED: %d over-claimed profile(s) - declared but "
              "not supported by the content" % len(report['overclaimed']))
    else:
        print("  Conformance INCONSISTENT (under-claimed only; advisory)")
    return agree


# A root-level anyOf/oneOf failure reports "<the entire instance> is not valid
# under any of the given schemas" -- jsonschema interpolates the whole document
# into the message and names no property, so the one line you get says nothing
# about what to fix. Every CDIF union branches on @type, and most of this
# register's class targets are anyOf [inline class, {@id} reference], so this is
# the DEFAULT shape of a failure here, not an edge case. It is also why
# audit/test tooling has to discount anyOf messages as evidence: the whole
# instance is in the string, so any token you search for "matches".
#
# The useful errors are in error.context -- the sub-errors each branch produced.
# Report the deepest of those by path, because path depth is how far a branch got
# before failing, and the branch that got furthest is nearly always the intended
# one.

def _leaf_errors(error):
    """Flatten an error tree to the sub-errors that have no sub-errors of their own."""
    if not error.context:
        return [error]
    out = []
    for sub in error.context:
        out.extend(_leaf_errors(sub))
    return out


def _is_discriminator(err):
    """True for a branch-selection failure -- a const/enum on @type.

    These are not defects, they are the other branches declining the instance, so
    they are ranked last. They are still reported when nothing else is available,
    because sometimes @type really is the thing that is wrong.
    """
    return (err.validator in ('const', 'enum', 'contains')
            and err.absolute_path and str(err.absolute_path[-1]) == '@type')


def explain_error(error, limit=3):
    """Lines naming a property and a path for one validation error.

    Returns the top-level message unchanged when it is already specific.
    """
    leaves = _leaf_errors(error)
    if len(leaves) == 1 and leaves[0] is error:
        path = '/'.join(str(p) for p in error.absolute_path)
        return [f"  - /{path}: {error.message}"]

    # Dedupe first: sibling branches of a union differ in their @type pin but
    # share the rest, so the same real defect is reported once per branch -- 15
    # leaves collapsing to 3 distinct ones is typical.
    seen, unique = set(), []
    for e in leaves:
        key = (tuple(str(x) for x in e.absolute_path), e.validator, e.message)
        if key not in seen:
            seen.add(key)
            unique.append(e)
    leaves = unique
    leaves.sort(key=lambda e: (_is_discriminator(e), -len(e.absolute_path)))
    lines = [f"  - /{'/'.join(str(p) for p in error.absolute_path)}: "
             f"no branch of {error.validator} accepted this node; "
             f"closest {min(limit, len(leaves))} of {len(leaves)} branch errors:"]
    for e in leaves[:limit]:
        path = '/'.join(str(p) for p in e.absolute_path)
        msg = e.message
        if len(msg) > 300:
            msg = msg[:300] + ' ...'
        lines.append(f"      /{path}: [{e.validator}] {msg}")
    return lines


def validate_against_schema(framed, schema_path):
    """Validate framed document against JSON Schema"""
    print(f"Loading schema: {schema_path}")
    with open(schema_path, 'r', encoding='utf-8') as f:
        schema = json.load(f)

    # Use Draft 2020-12 validator
    validator = Draft202012Validator(schema)
    errors = list(validator.iter_errors(framed))

    return {
        'valid': len(errors) == 0,
        'errors': errors
    }


def main():
    parser = argparse.ArgumentParser(
        description='CDIF JSON-LD Framing and Validation Tool',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Frame and print output (schema/frame auto-detected from this directory)
  python FrameAndValidate.py my-metadata.jsonld

  # Frame with explicit frame and save output
  python FrameAndValidate.py my-metadata.jsonld --frame cdifCore-frame.jsonld -o framed.json

  # Validate against an explicit schema
  python FrameAndValidate.py my-metadata.jsonld -v --schema cdifCoreStructuredSchema.json
"""
    )
    parser.add_argument('input', help='Input JSON-LD file to process')
    parser.add_argument('-o', '--output', help='Write framed output to file')
    parser.add_argument('-v', '--validate', action='store_true', help='Validate against JSON Schema')
    parser.add_argument('--schema', default=None,
                        help='Path to JSON Schema (default: the single *Schema*.json beside this script)')
    parser.add_argument('--frame', default=None,
                        help='Path to JSON-LD frame (default: the single *-frame.jsonld beside this script)')
    parser.add_argument('--conformance', action='store_true',
                        help='detect which CDIF profiles the framed document conforms to '
                             '(from its content) and rewrite schema:subjectOf/dcterms:conformsTo '
                             'to declare them (requires detect_conformance.py from the validation repo)')

    args = parser.parse_args()
    overclaimed = []

    # Resolve auto-detected defaults when not given explicitly.
    schema_path = (args.schema
                   or _auto_default(['*Schema*.json', '*schema*.json'], 'schema')
                   or _schema_from_conformance(args.input))
    frame_path = args.frame or _select_frame(args.input)

    try:
        framed = frame_cdif_document(args.input, frame_path)

        # The document as authored. Both the --conformance rewrite and the -v
        # consistency check read conformance from this rather than from `framed`,
        # because framing is lossy.
        try:
            with open(args.input, "r", encoding="utf-8") as f:
                source_doc = json.load(f)
        except Exception:
            source_doc = None

        if args.conformance:
            uris = detect_and_apply_conformance(framed, source_doc)
            if uris is None:
                print("\n--conformance: detect_conformance.py not found (or rdflib "
                      "missing); leaving conformsTo unchanged.", file=sys.stderr)
            else:
                print("\nDetected CDIF conformance (written to schema:subjectOf/dcterms:conformsTo):")
                for u in uris:
                    print(f"  {u}")

        if args.output:
            with open(args.output, 'w', encoding='utf-8') as f:
                json.dump(framed, f, indent=2)
            print(f"Framed output written to: {args.output}")
        elif not args.validate:
            print("\nFramed output:")
            print(json.dumps(framed, indent=2))

        if args.validate:
            if not schema_path:
                # Say which of the two routes failed. "pass --schema" alone left
                # the reader to discover that several schemas were present and
                # that declared conformance is consulted when they are.
                found = sorted({p.name
                                for pat in ('*Schema*.json', '*schema*.json')
                                for p in SCRIPT_DIR.glob(pat)
                                if p.name not in NOT_A_SCHEMA})
                print("Error: no schema given and none could be resolved; pass "
                      "--schema.", file=sys.stderr)
                if len(found) > 1:
                    print("  %d schemas sit beside this script, so there is no "
                          "single default: %s" % (len(found), ", ".join(found)),
                          file=sys.stderr)
                    if (SCRIPT_DIR / CONFORMANCE_MAP_NAME).exists():
                        print("  %s was consulted and matched nothing: the record "
                              "declares no dcterms:conformsTo, or none of the "
                              "profiles it declares maps to a schema present here "
                              "(provenance, manifest, data_structure and core map "
                              "to SHACL shapes only)." % CONFORMANCE_MAP_NAME,
                              file=sys.stderr)
                elif not found:
                    print("  no *Schema*.json found beside this script at all.",
                          file=sys.stderr)
                sys.exit(2)
            # Among the validation tests: does the record's declared
            # conformsTo agree with what its content actually supports?
            # Skipped after --conformance, which has just rewritten the
            # declaration to the detected set, making agreement trivial.
            if not args.conformance:
                report = check_conformance_consistency(framed, source_doc)
                if report is None:
                    print("\nConformance check skipped: detect_conformance.py "
                          "not found (or rdflib missing).")
                else:
                    report_conformance_consistency(report)
                    overclaimed = report['overclaimed']

            print("\nValidating against schema...")
            result = validate_against_schema(framed, schema_path)

            if result['valid']:
                print("Validation PASSED")
            else:
                print("Validation FAILED")
                print("\nErrors:")
                for error in result['errors']:
                    for line in explain_error(error):
                        print(line)
                sys.exit(1)

            # Deferred to here so a schema failure reports its errors first
            # rather than being masked by the conformance exit.
            if overclaimed:
                print("\nFAILED: conformsTo declares %d profile(s) the content "
                      "does not support:" % len(overclaimed))
                for uri in overclaimed:
                    print("  %s" % uri)
                sys.exit(1)

        print("\nDone!")

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()
