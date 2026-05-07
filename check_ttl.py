import sys
from rdflib import Graph

def check_ttl(file_path):
    g = Graph()
    try:
        g.parse(file_path, format="turtle")
        print(f"Success: {file_path} is valid Turtle syntax.")
        return 0
    except Exception as e:
        print(f"Error parsing {file_path}:")
        print(e)
        return 1

if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(check_ttl(sys.argv[1]))
    else:
        # Default to LegalRuleOntology.ttl in current dir if no arg
        sys.exit(check_ttl("LegalRuleOntology.ttl"))
