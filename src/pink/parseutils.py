"""
Utility functions for parsing and correcting the dataframes from the spreadsheet.
"""

import re
import sys
from pathlib import Path

import dateutil
import pandas as pd
from ontopy.exceptions import NoSuchLabelError
from tripper.errors import NamespaceError

sys.path.append(str(Path(__file__).resolve().parents[1]))


TERMDEF_URL = (
    "https://docs.google.com/spreadsheets/d/"
    "1o1buVRFL5wIrFxGDG6Oo7EDnA7dgxxoZRpa2JpwX0BU/export?format=csv&"
    "gid=896757873"
)

PREFIXES: dict[str, str] = {
    "mw": "https://modelwave.it/",
    "rights": "http://publications.europa.eu/resource/authority/access-right/",
    "datasettype": "https://pink-project.eu/datasettype/",
    "qsar": "https://pink-project.eu/qsar/",
    "pink": "https://pink-project.eu/",
    "pinkag": "https://pink-project.eu/agent/",
    "pinksw": "https://pink-project.eu/sw/",
    "pinkds": "https://pink-project.eu/dataset/",
    "pinkonto": "https://pink-project.eu/onto/",
    "empa": "https://empa.ch/",
    "empadm": "https://empa.ch/datamodel/",
    "oboowl": "http://www.geneontology.org/formats/oboInOwl#",
    "obo": "http://purl.obolibrary.org/obo/",
    "chemowl": "http://www.semanticweb.org/ontologies/cheminf.owl#",
    "cheminf": "http://semanticscience.org/resource/",
    "omics": "http://pink-project.eu/omics/",
    "ssbd": "https://w3id.org/ssbd/",
    "owl": "http://www.w3.org/2002/07/owl#",
    "dcat": "http://www.w3.org/ns/dcat#",
    "emmo": "https://w3id.org/emmo/hume#",
    "dcterm": "http://purl.org/dc/terms/",
    "ddoc": "https://w3id.org/emmo/application/datadoc#",
 
}


def _load_termdefs() -> pd.DataFrame:
    """Read the fixed term definitions spreadsheet."""
    return pd.read_csv(TERMDEF_URL, skiprows=2)


_TERMDEFS = _load_termdefs()

list_columns: list[str] = [
    *_TERMDEFS.loc[
        _TERMDEFS["SingleValue"] == False, "Tripper_keyword"
    ]]#.tolist(),


NON_LIST_COLUMNS = {
    "@id",
    "@type",
    "distribution.accessURL",
    "distribution.downloadURL",
}


property_iri_dict: dict[str, str] = {
    prop: iri
    for prop, iri in zip(_TERMDEFS["Property"], _TERMDEFS["Tripper_keyword"])
}


def convert_to_iri(value, prefixes=PREFIXES):
    """
    Convert a value to an IRI if it starts with a known prefix.
    If the value is empty or NaN, return it as is."""
    if pd.isna(value) or str(value).strip() == "":
        return value  # Return as is if empty or NaN
    value = str(value).strip()
    for prefix, iri in prefixes.items():
        if value.startswith(prefix + ":"):
            return value.replace(prefix + ":", iri)
    return value


def add_prefix(value, prefix="pink"):
    """Add prefix to value if it does not already have one and is not empty.
    If the value is a list, apply the function to each element in the list and return a new list.
    """
    if isinstance(value, list):
        return [add_prefix(v, prefix) for v in value]
    if pd.isna(value) or str(value).strip() == "":
        return value  # Return as is if empty or NaN
    value = str(value).strip()
    if (
        not value.startswith("http://")
        and not value.startswith("https://")
        and ":" not in value
    ):
        return ":".join([prefix, value])
    return value


def remove_extra_text(value):
    """Correct the value by removing everything after
    the first space.

    For pink, this is done specifically in the tierLevel column,
    as some curators desired explanations on the tier level,
    which should be removed.
    """
    if isinstance(value, list):
        return [remove_extra_text(v) for v in value]
    if pd.isna(value) or str(value).strip() == "":
        return value  # Return as is if empty or NaN
    return value.strip().split(" ")[0]


def merge_columns(row, class_cols, prefix=None):
    """
    Merge values from multiple columns into a single list.

    If `prefix` is given (e.g. ``"ssbd"``), it is prepended to each value
    that does not already contain a colon (i.e. is not already a prefixed
    name or IRI).
    """
    values = []

    for col in class_cols:
        cell = row[col]

        if isinstance(cell, list):
            parts = cell

        elif pd.isna(cell):
            continue
        else:
            parts = str(cell).split(",")

        # Clean whitespace and optionally add prefix
        cleaned = [p.strip() for p in parts if p.strip()]
        if prefix:
            cleaned = add_prefix(cleaned, prefix)
        values.extend(cleaned)

    return values


def split_to_list(value):
    """
    Split value to a list on comma, semicolon, pipe, or space,
    and clean whitespace.
    Return None if empty or NaN.
    Return value as is if it is not a string (e.g. already a list).
    """
    if not isinstance(value, str):
        return value  # Return as is if not a string
    if pd.isna(value) or str(value).strip() == "":
        return None  # Return None if empty or NaN
    # Split on comma, semicolon, pipe, or space
    parts = re.split(r"\s*[,;|]\s*", value) 
    # Clean whitespace and remove empty strings
    cleaned = [p.strip() for p in parts if p.strip() != ""]
    return cleaned


def expand_df(df: pd.DataFrame, verbose=False) -> pd.DataFrame:
    """
    Normalize list-valued columns for CSV export.

    Any column containing list values is kept as a single column and renamed
    with a ``[?sep=;]`` suffix. List values are serialized as semicolon-
    separated strings.

    The index is kept, so that each row can be traced back to its row
    in the input table.
    """
    out = df.copy()

    rename_map: dict[str, str] = {}
    for col in out.columns:
        is_list_col = out[col].apply(lambda v: isinstance(v, list)).any()
        if not is_list_col:
            continue
        if verbose:
            print("column", col, "is a list column")
        if not col.endswith("[?sep=;]"):
            rename_map[col] = f"{col}[?sep=;]"

        out[col] = out[col].apply(
            lambda v: (
                ";".join(
                    str(x).strip()
                    for x in v
                    if pd.notna(x) and str(x).strip() != ""
                )
                if isinstance(v, list)
                else v
            )
        )

    if rename_map:
        out = out.rename(columns=rename_map)

    # clean the output (not the original df)
    out = out.map(lambda x: x.strip() if isinstance(x, str) else x)
    out = out.replace(r"^\s*$", "", regex=True).fillna("")

    return out


def check_for_individual_uri(uri: str, ontology, verbose=False) -> str:
    """
    Check values in columns that expect an identifier.
    If they are a URI (starting with http://, https://, or prefix:),
    check that they exist in the ontology. If so, replace with the IRI.
    """

    def case_variations(text: str) -> list[str]:
        """Return unique case variants for ontology lookup.
        This is a bit risky since there is not reason this will work.
        In particular acronyms will not work."""
        candidates = [
            text,
            text.lower(),
            text.upper(),
            text.title(),
            text.capitalize(),
        ]
        # Preserve order while removing duplicates.
        return list(dict.fromkeys(candidates))

    def process_value(val, verbose=False):
        """
        Do the analysis of the value to find if it corresponds to an IRI
        in the ontology.
        This is done only because people do not want to use the
        IRIs directly but prefer to use rdfs:label
        """
        if not isinstance(val, str):
            return None

        val = val.strip()
        if not val:
            return None

        # Detect URI-like values with prefixes corresponding to the chosen ontology
        lookup_val = val
        if ":" not in lookup_val:   # if no prefix is given, search find IRI by rdfs:label
            for candidate in case_variations(lookup_val.strip()):
                try:
                    term = ontology.get_by_label(candidate)
                    if verbose:
                        print(f"Replacing {val} with IRI: {term.iri}")
                    return term.iri
                except (NoSuchLabelError, AttributeError):
                    pass
        else: 
            if " " in val:
                print(
                    f"Value '{val}' looks like a URI but contains spaces. Smart to check this."
                )
                return None
            
            if val.startswith(("http://", "https://")):  # full IRI: look it up directly
                try:
                    return ontology.get_by_label(val).iri
                except (NoSuchLabelError, AttributeError):
                    return None

            for prefix in PREFIXES.keys():
                if lookup_val.startswith(prefix):
                    lookup_val = convert_to_iri(lookup_val)
                    if lookup_val is None: 
                        break
                    try:
                        term = ontology.get_by_label(lookup_val)
                        if verbose:
                            print(f"Replacing {val} with IRI: {term.iri}")
                        return term.iri
                    except (NoSuchLabelError, AttributeError):
                        pass
                    break
        
        return None

    return process_value(uri, verbose=verbose)

def use_uris(value, ontology, verbose=False, prefixes=PREFIXES):
    if isinstance(value, list):
        return [use_uris(v, ontology, verbose=verbose, prefixes=prefixes) for v in value]

    if isinstance(value, str) and ":" in value and not value.startswith(("http://", "https://")):
        prefix, value_without_prefix = value.split(":", 1)  # look up by label, e.g. ssbd:safety assessment
        new_value = check_for_individual_uri(value_without_prefix, ontology, verbose=verbose)
        # A wrong prefix is not fixed: the term found must be in the namespace of the prefix
        if new_value is not None and not new_value.startswith(prefixes.get(prefix, "\0")):
            new_value = None
    else:
        new_value = check_for_individual_uri(value, ontology, verbose=verbose)
    if new_value is not None:
        return new_value
    return value

def check_for_uris(df: pd.DataFrame, ontology, context, verbose=False) -> pd.DataFrame:
    def expects_identifier(column, verbose=False) -> bool:
        if column == "@id":
            return True
        context_column = column
        if isinstance(column, str) and "." in column:
            context_column = column.rsplit(".", 1)[-1]

        try:
            if context.isref(context_column):
                return True
            definition = context.getdef(context_column)
        except (KeyError, ValueError, TypeError, NamespaceError):
            return False

        return definition.get("@type") in {"@id", "xsd:anyURI"}

    id_columns = [column for column in df.columns if expects_identifier(column, verbose=verbose)]
    prefixes = context.get_prefixes() | PREFIXES  # e.g. prov is only in the context
    new_df = df.copy()
    new_df[id_columns] = df[id_columns].map(
        lambda value: use_uris(value, ontology, verbose=verbose, prefixes=prefixes)
    )

    # Record terms that were resolved by their label (not just by expanding the prefix),
    # e.g. ssbd:SmallMolecule -> https://w3id.org/ssbd/MicroMolecule, so that they can be reported.
    aslist = lambda v: v if isinstance(v, list) else [v]
    resolved = []
    for column in id_columns:
        for row in df.index:
            for old, new in zip(aslist(df.at[row, column]), aslist(new_df.at[row, column])):
                if isinstance(old, str) and new != old and new != convert_to_iri(old, prefixes):
                    resolved.append((row, column, old, new))
    new_df.attrs["resolved"] = resolved

    return new_df


def correct_pink_dataframes(df, ontology, context, verbose=False):
    """
    Correct the pink dataframes by:
    - Adding prefixes to values in certain columns
    - Merging class columns into a single column
    - Splitting columns with multiple values into lists
    - Checking for URIs and replacing with IRIs from the ontology
    """
    # Remove columns that have nan as header (these are from empty columns in the spreadsheet)
    df = df.loc[:, ~df.columns.isna()]
    # Remove all columns starting with 'Datum' (these go into the datamodel)
    df = df.drop(
        columns=[col for col in df.columns if col.startswith("datum")]
    )
    # Remove Unamed columns
    df = df.loc[:, ~df.columns.str.contains("^Unnamed")]
    # Remove the all columns that have '(comment)' in their name
    # These are for the curators filling out the spreadsheet and should
    # be looked at with them.
    df = df.drop(columns=[col for col in df.columns if "(comment)" in col])
    df.rename(columns=property_iri_dict, inplace=True)
    #  remove rows with empty @id
    df.dropna(subset=["@id"], inplace=True)
    # Convert releaseDate to ISO format (YYYY-MM-DD)
    if "releaseDate" in df.columns:
        df["releaseDate"] = df["releaseDate"].apply(
            lambda x: (
                dateutil.parser.parse(x).isoformat() if pd.notna(x) else None
            )
        )

    # correct tier level
    if "inTierLevel" in df.columns:
        df["inTierLevel"] = df["inTierLevel"].apply(remove_extra_text)

    # Add prefixes to values
    if "accessRights" in df.columns:
        df["accessRights"] = df["accessRights"].apply(
            add_prefix, prefix="rights"
        )

    for col in ["inTierLevel"]:
        if col in df.columns:
            df[col] = df[col].apply(add_prefix, prefix="ssbd")

    for col in ["@id"]:
        if col in df.columns:
            df[col] = df[col].apply(add_prefix, prefix="pink")


    # Change possible lists to lists
    for col in set(list_columns).intersection(df.columns):
        if col in NON_LIST_COLUMNS:
            continue
        df[col] = df[col].apply(split_to_list)

    # Resolve URI-like terms before list serialization so list elements
    # are handled one-by-one.
    df = check_for_uris(df, ontology, context)
    expanded_df = expand_df(df, verbose=verbose)

    return expanded_df
