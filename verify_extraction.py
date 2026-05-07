import sys
import os

# Add services to path
sys.path.append(os.getcwd())

from services.common.ingestion_extraction import extract_laws_and_articles

def test_hipaa_hierarchy():
    text = """
TITLE I - HEALTH CARE ACCESS
PART 1 - PORTABILITY
Section 101 - Through ERISA
Some text here.
Sec. 102 - Through PHSA
Other text.
"""
    laws = extract_laws_and_articles(text, jurisdiction_hint="US_HIPAA", law_id="HIPAA")
    assert len(laws) == 1
    articles = laws[0].articles
    assert len(articles) == 2
    
    # Check hierarchical titles
    assert "TITLE I - HEALTH CARE ACCESS > PART 1 - PORTABILITY > Section 101" in articles[0].title
    assert "TITLE I - HEALTH CARE ACCESS > PART 1 - PORTABILITY > Sec. 102" in articles[1].title
    
    print("✅ HIPAA Hierarchy Test Passed")

def test_quoted_sections():
    text = """
PART 7 - ACCESS
''Sec. 701. Portability
Content of section 701.
"""
    laws = extract_laws_and_articles(text, jurisdiction_hint="US_HIPAA", law_id="HIPAA")
    assert len(laws) == 1
    assert laws[0].articles[0].article_number == "701."
    print("✅ Quoted Sections Test Passed")

def test_pdpl_regression():
    text = """
Personal Data Protection Law
Article 1
Definitions.
"""
    laws = extract_laws_and_articles(text, jurisdiction_hint="KSA", law_id="PDPL")
    assert len(laws) == 1
    assert laws[0].articles[0].article_number == "1"
    assert laws[0].title == "Personal Data Protection Law"
    print("✅ PDPL Regression Test Passed")

if __name__ == "__main__":
    try:
        test_hipaa_hierarchy()
        test_quoted_sections()
        test_pdpl_regression()
        print("\n✨ All Verification Tests Passed! ✨")
    except Exception as e:
        print(f"❌ Test Failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
