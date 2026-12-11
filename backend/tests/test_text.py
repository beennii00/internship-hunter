from app.discovery import text as t


def test_classify_bilingual():
    assert t.classify("Becario/a Desarrollo .NET") == "INTERNSHIP"
    assert t.classify("Prácticas en Ciberseguridad") == "INTERNSHIP"
    assert t.classify("Software Engineering Intern") == "INTERNSHIP"
    assert t.classify("Junior Backend Developer", "Ofrecemos prácticas curriculares con convenio") == "INTERNSHIP"
    assert t.classify("BECAS BBVA AREAS DE TECNOLOGIA") == "INTERNSHIP"
    assert t.classify("Praktikum Software Development") == "INTERNSHIP"
    assert t.classify("Senior Backend Engineer") == "EMPLOYMENT"
    assert t.classify("Internal Tools Engineer") == "EMPLOYMENT"  # 'internal' is not 'intern'


def test_tech_role_filter():
    for ok in ["Desarrollador Full Stack", "Data Engineer", ".NET Developer", "Consultor tecnológico junior",
               "IT Risk Analyst", "Ingeniero/a de Software", "Becario Desarrollo"]:
        assert t.is_tech_role(ok), ok
    for no in ["Account Executive", "Office Manager", "Mechanical Technician", "Business Development Intern",
               "Becario Desarrollo de Negocio", "Digital Marketing Specialist",
               "Beca Estrategia y Desarrollo Corporativo", "Group Product Manager - Digital Asset Management"]:
        assert not t.is_tech_role(no), no


def test_location_kind():
    assert t.location_kind("Valencia, Spain") == "VALENCIA"
    assert t.location_kind("Paterna (Valencia)") == "VALENCIA"
    assert t.location_kind("Madrid") == "SPAIN"
    assert t.location_kind("Remote - Europe") == "REMOTE_EU"
    assert t.location_kind("Remote", remote_flag=True) == "REMOTE_EU"
    assert t.location_kind("Remote - US only") is None
    assert t.location_kind("Berlin, Germany") is None
    assert t.location_kind("Barcelona", remote_flag=True) == "REMOTE_EU"
    assert t.location_kind("Remote (Germany)") is None and t.location_kind("Remote Poland") is None
    assert t.location_kind("Anywhere in France") is None
    assert t.location_kind("Anywhere in France, Belgium, Spain") == "REMOTE_EU"


def test_years_need_experience_context():
    assert t.min_years("We were founded 10 years ago. Requirements: 2+ years of experience in C#") == 2
    assert t.min_years("Experiencia mínima de 3 años") == 3
    assert t.min_years("Great team, 20 years in business") is None


def test_technologies_and_dedupe_keys():
    assert {"C#", ".NET", "SQL Server", "Azure"} <= set(t.technologies("C# / ASP.NET Core, SQL Server, Azure"))
    assert "Java" not in t.technologies("JavaScript only")
    assert t.domain_of("https://www.Acme.es/careers") == "acme.es"
    assert t.domain_of("https://boards.greenhouse.io/acme") is None
    assert t.canonical_url("https://Jobs.acme.es/x/?utm=1#a") == "https://jobs.acme.es/x"
    assert t.job_hash("Acme S.L.", "Backend Dev", "Valencia") == t.job_hash("acme", "Backend  dev", "valencia")


def test_fit_score_rewards_internship_in_valencia_with_matching_skills():
    good = {"title": "Becario .NET", "description": "C#, .NET, SQL. Inglés valorable.", "technologies": ["C#", ".NET", "SQL"],
            "classification": "INTERNSHIP", "min_years": None, "location_kind": "VALENCIA"}
    bad = {"title": "Senior Java Architect", "description": "8+ years experience. Fluent German required.",
           "technologies": ["Java", "Kubernetes"], "classification": "EMPLOYMENT", "min_years": 8, "location_kind": "SPAIN"}
    g, why = t.fit_score(good, ["C#", ".NET", "SQL"], ["C# / .NET"])
    b, _ = t.fit_score(bad, ["C#", ".NET", "SQL"], [])
    assert g >= 90 and b <= 25, (g, b)
    assert "internship" in why and "3/3" in why


def test_shops_are_not_tech_companies():
    assert not t.is_tech_company("datune - foto carnet-informática", "service")
    assert not t.is_tech_company("PCBox Valencia", "electronics_store, store")
    assert not t.is_tech_company("Plaza Marketing", "marketing_consultant, consultant")
    assert t.is_tech_company("Ejemplo Lab | Desarrollo de Software", "consultant, service")
    assert t.is_tech_company("Acme Techology Solutions S.L.", "corporate_office")
    assert t.is_tech_company("Ruzafa Digital", "marketing_consultant")
