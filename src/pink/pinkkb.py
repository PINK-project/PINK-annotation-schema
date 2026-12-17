"""
Utility for getting classes defined in PINKKB.
Note that for this to work out ofthe box 
the tripper config-file must be configured:
```~/.config/tripper/session.yaml
PINKKB:
  backend: sparqlwrapper
  base_iri: https://graphdb.pink-project.eu/repositories/pinkish
  update_iri: https://graphdb.pink-project.eu/repositories/pinkish/statements
  username: you pink kb username
  password: KEYRING
```
You can also add the password in plantext, but that is not preferred.
"""

from tripper import Session, OWL
import hashlib
import json
import re
import unicodedata

# File with the classes in the KB, written by prepare-tables and read by generate-graph
KB_CLASSES_FILE = "pinkkb_classes.json"

# Classes in the KB: resources typed owl:Class or rdfs:Class, or with a parent class.
# The label is optional: it is used for the JSON-LD term (see classes_context).
CLASSES_QUERY = """
PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX owl:  <http://www.w3.org/2002/07/owl#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>

SELECT ?class (SAMPLE(COALESCE(?prefLabel, ?rdfsLabel)) AS ?label)
WHERE {
    {
        VALUES ?classType { owl:Class rdfs:Class }
        ?class rdf:type ?classType .
    }
    UNION
    {
        ?class rdfs:subClassOf ?parent .
        FILTER(isIRI(?parent))
    }
    FILTER(isIRI(?class))

    OPTIONAL {
        ?class skos:prefLabel ?prefLabel .
        FILTER(LANG(?prefLabel) = "" || LANGMATCHES(LANG(?prefLabel), "en"))
    }

    OPTIONAL {
        ?class rdfs:label ?rdfsLabel .
        FILTER(LANG(?rdfsLabel) = "" || LANGMATCHES(LANG(?rdfsLabel), "en"))
    }
}
GROUP BY ?class
"""


def jsonld_term(label: str) -> str:
    """Convert a label into a conservative JSON-LD term."""
    term = unicodedata.normalize("NFKD", label)
    term = term.encode("ascii", "ignore").decode("ascii")
    term = re.sub(r"[^A-Za-z0-9_-]+", "_", term)
    term = term.strip("_-")

    # Avoid JSON-LD keywords and ambiguous leading characters.
    if not term or term.startswith("@") or term[0].isdigit():
        term = f"Class_{term}"

    return term


def classes_context(triplestore, reserved=()):
    """Return a JSON-LD context with all the classes in the KB `triplestore`.

    The classes are given the type owl:Class, so that tripper knows that they are
    classes, e.g. to make a restriction for a relation to a class.
    A class is a resource typed owl:Class or rdfs:Class, or with a parent class (see CLASSES_QUERY).
    The JSON-LD term is made from its label. A class without a label, or whose term is
    in `reserved` (the terms of the context it is added to, e.g. the SSbD context),
    has its IRI as term, so that it cannot replace a term of the ontology (e.g. Computation).
    """
    classes = {"@context": {}}
    terms = classes["@context"]
    rows = sorted((str(c), str(label) if label else None)
                  for c, label in triplestore.query(CLASSES_QUERY))
    for class_iri, label in rows:
        name = jsonld_term(label) if label else class_iri
        if name in reserved:
            name = class_iri

        # Prevent two normalized labels from silently overwriting each other.
        if name in terms and terms[name]["@id"] != class_iri:
            suffix = hashlib.sha1(
                str(class_iri).encode("utf-8")
            ).hexdigest()[:8]
            name = f"{name}_{suffix}"

        terms[name] = {
            "@id": class_iri,
            "@type": OWL.Class,
        }

    return classes


def pinkkb_classes(context=None):
    """
    Returns a context with all the classes in the PINK KB.
    This can then be merged with other cotexts at will.
    If the tripper `context` it will be merged with is given, a class whose term
    is already in it gets its IRI as term (see `classes_context`).
    """
    reserved = context.get_context_dict() if context is not None else ()
    return classes_context(Session().get_triplestore("PINKKB"), reserved)


# Characters that may not appear in an IRI written as <...> in SPARQL
_UNSAFE_IRI = re.compile(r'[\s<>"{}|^`\\]')


class PinkKB:
    """Look up resources in the PINK KB, for the validation of the documentation tables.

    Used for values that are neither in the SSbD Core ontology nor in the spreadsheet,
    e.g. an individual activity in `wasGeneratedBy` that was documented earlier.
    The answers are cached, so that each IRI is only looked up once.
    The classes in the KB are queried once (see `classes_context`): they decide whether
    a value is a class, the same way as for generate-graph, which can use the context
    written by `write_classes_context` instead of querying the KB again.
    If the KB cannot be reached, a message is printed once and nothing more is looked up.
    """

    def __init__(self, triplestore, name="PINKKB", context=None):
        self.triplestore = triplestore
        self.name = name
        # Terms that the KB classes may not replace (see classes_context)
        self.reserved = context.get_context_dict() if context is not None else {}
        self.available = True
        self._cache = {}
        self._classes = None  # the context of classes_context(), once queried
        self._class_iris = None

    def _unavailable(self, exc):
        print(f"\nWarning: the {self.name} could not be queried ({exc}). "
              "Values are not looked up in the KB.\n")
        self.available = False

    def classes_context(self):
        """Return the JSON-LD context with the classes in the KB (see `classes_context`),
        or None if the KB cannot be reached."""
        if self._classes is None and self.available:
            try:
                self._classes = classes_context(self.triplestore, self.reserved)
            except Exception as exc:  # pylint: disable=broad-except
                self._unavailable(exc)
        return self._classes

    def is_class(self, iri):
        """Whether `iri` is a class in the KB, as seen by generate-graph (see `classes_context`).

        Returns None if the KB cannot be reached.
        """
        context = self.classes_context()
        if context is None:
            return None
        if self._class_iris is None:
            self._class_iris = {d["@id"] for d in context["@context"].values()}
        return iri in self._class_iris

    def write_classes_context(self, path):
        """Write the context with the classes in the KB to `path` (a JSON file), for generate-graph.

        Returns whether it was written (not if the KB cannot be reached).
        """
        context = self.classes_context()
        if context is None:
            return False
        with open(path, "w", encoding="utf-8") as f:
            json.dump(context, f, indent=2)
        return True

    @classmethod
    def connect(cls, name="PINKKB", context=None):
        """Connect to the KB configured as `name` in the tripper session file (see above).

        `context` is the tripper context that the KB classes will be added to (see classes_context).
        """
        return cls(Session().get_triplestore(name), name, context)

    def lookup(self, iri):
        """Return the types and parents of `iri` in the KB, as (types, parents).

        Returns None if the KB says nothing about `iri` (no rdf:type or rdfs:subClassOf),
        or if the KB cannot be reached.
        """
        if iri in self._cache:
            return self._cache[iri]
        if not self.available or not iri.startswith(("http://", "https://")) or _UNSAFE_IRI.search(iri):
            return None
        query = f"""
PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT DISTINCT ?p ?o
WHERE {{
    <{iri}> ?p ?o .
    FILTER(?p IN (rdf:type, rdfs:subClassOf) && isIRI(?o))
}}
"""
        try:
            rows = self.triplestore.query(query)
        except Exception as exc:  # pylint: disable=broad-except
            self._unavailable(exc)
            return None
        types = [str(o) for p, o in rows if str(p).endswith("#type")]
        parents = [str(o) for p, o in rows if str(p).endswith("#subClassOf")]
        result = (types, parents) if types or parents else None
        self._cache[iri] = result
        return result
