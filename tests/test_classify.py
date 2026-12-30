import unittest

from jobscraper.classify import JUNIOR, UNPAID, classify, drop_reason, hidden, pay_on_page, worth_a_look, words
from jobscraper.model import Job
from jobscraper.sources.freehire import _region


def job(title, location="Cluj-Napoca, Cluj, Romania", source="t", **kw):
    return Job(source=source, id="1", url="u", title=title, location=location, **kw)


class Classify(unittest.TestCase):
    def test_cluj_any_mode_kept(self):
        for mode in ("on-site", "hybrid", "remote", ""):
            self.assertIsNotNone(classify(job("Software Engineer Intern", mode=mode)), mode)

    def test_outside_cluj_only_remote(self):
        self.assertIsNone(classify(job("Java Intern", "Bucharest, Romania", mode="hybrid")))
        self.assertIsNone(classify(job("Java Intern", "Bucharest, Romania")))
        self.assertEqual(classify(job("Java Intern", "Bucharest, Romania", mode="remote"))["eligible"], "yes")

    def test_not_internship_or_senior(self):
        self.assertIsNone(classify(job("Software Engineer")))
        self.assertIsNone(classify(job("Senior Java Developer (mentor for interns)")))
        self.assertIsNone(classify(job("Internal Audit Specialist")))

    def test_program_types(self):
        for t in ("Working Student Software Development", "Java Developer Trainee", "Endava Software Academy",
                  "QA Bootcamp 2027", "Pre-Employment Program - Embedded C"):
            self.assertIsNotNone(classify(job(t)), t)
        self.assertIsNone(classify(job("Software Engineering Graduate Program 2027")))
        self.assertIsNone(classify(job("Technology Graduate Scheme")))

    def test_offers_as_utcn_and_ubb_announce_them(self):  # all real, spring 2026
        for title in ("Accenture Summer Practice", "Summer Practice Program in Software Engineering", "Engineering Internship and Engineering Graduate Programme - London Stock Exchange"):
            self.assertIsNotNone(classify(job(title, source="utcn")), title)

    def test_titles_we_used_to_lose(self):  # all real, Dec 2026
        for t in ("Working Student Production IT", "Cloud Architect Internship", "Software Developer Intership", "Desarrollador Pasante",
                  "Software Engineer Intern, Trading Systems", "Firmware Engineer Student Worker"):
            self.assertIsNotNone(classify(job(t)), t)
        for t in ("Working Student Production", "Software Internship Manager", "Lead Developer, Internship Program", "Sales Intern"):
            self.assertIsNone(classify(job(t)), t)

    def test_text_that_calls_the_job_an_internship(self):
        tagged = dict(source="freehire", level="internship", mode="remote")
        for text in ("The position begins as a 3-month remote internship.", "Internship Duration: 3 months",
                     "As an AI Systems Analyst Intern, you will build agents."):
            self.assertIsNotNone(classify(job("Data Scientist", "Remote", description=text, **tagged)), text)
        for text in ("2 years of experience, internships don't count.", "You will mentor our interns."):
            self.assertIsNone(classify(job("Data Scientist", "Remote", description=text, **tagged)), text)
        self.assertIsNone(classify(job("Data Scientist", "Remote", mode="remote", description="Internship Duration: 3 months")))

    def test_open_to_candidates_worldwide(self):
        for text, want in (("Open to all candidates worldwide.", "unclear"), ("Open to candidates anywhere in India.", "restricted")):
            self.assertEqual(classify(job("Web Intern", "Perth", mode="remote", region="AU", description=text))["eligible"], want)

    def test_left_out_but_worth_a_look(self):
        eu = dict(source="freehire", mode="on-site")
        for j in (job("Software Engineer, Intern", "Bucharest", mode="on-site"), job("Software Engineering Intern", "Dublin", region="IE", **eu),
                  job("Python Intern", "Remote", mode="remote", description="This internship is unpaid.")):
            self.assertTrue(drop_reason(j) and worth_a_look(j), j)
        for j in (job("Software Engineering Intern", "Austin", region="US", **eu), job("Research Scientist Intern (PhD)", "Dublin", region="IE", **eu),
                  job("Working Student Software", "Berlin", region="DE", **eu), job("Marketing Intern", "Dublin", region="IE", **eu),
                  job("Java Intern", "Berlin", region="DE", description="Fluent German is needed.", **eu),
                  job("Python Intern", "Remote", mode="remote", region="US", description="This internship is unpaid.")):
            self.assertFalse(worth_a_look(j), j)

    def test_fees_and_hidden_companies(self):
        remote = dict(mode="remote")
        for text in ("A training fee of 6,000 is payable by candidates.", "Registration Fee: 299, mandatory for enrollment."):
            j = job("Python Intern", "Remote", description=text, **remote)
            self.assertEqual((drop_reason(j), worth_a_look(j)), ("it asks you to pay a fee", True), text)
        for text in ("We cover certification fees.", "There is no registration fee.", "UNICEF does not charge a processing fee."):
            self.assertIsNotNone(classify(job("Python Intern", "Remote", description=text, **remote)), text)
        j = job("Python Intern", company="ACME Technology Center Ltd")
        self.assertEqual(drop_reason(j), "")
        self.assertEqual([hidden(j.company, [n]) for n in ("acme", "technology center", "acm")], [True, True, False])

    def test_junior_jobs_are_set_apart_from_internships(self):
        why = lambda title, **kw: drop_reason(job(title, **kw))
        for title in ("Junior Software Developer", "Graduate Software Engineer", "Python Developer (Entry-level)", "Programator junior"):
            self.assertEqual(why(title), JUNIOR, title)
        for title in ("Junior Site Engineer", "Junior Financial Analyst", "Graduate Recruitment Analyst", "Senior Java Developer", "Junior Team Lead Java"):
            self.assertNotIn(why(title), ("", JUNIOR), title)
        self.assertEqual(why("Junior Java Intern"), "")
        self.assertNotEqual(why("Junior Java Developer", location="Berlin"), JUNIOR)
        self.assertEqual(why("Junior Java Developer", description="This position is unpaid."), UNPAID)

    def test_a_list_of_optional_languages(self):
        for text, langs in (("Knowledge of Spanish, French, or Russian is preferred but not required.", []), ("Good Dutch is helpful, but not required.", []),
                            ("Fluent German, French is a plus.", ["German"]), ("Fluent German required, French or Italian is a plus.", ["German"]),
                            ("Fluent German and French.", ["German"])):
            self.assertEqual(classify(job("Java Intern", description=text))["langs"], langs, text)

    def test_hours_in_a_range(self):
        for text, hours in (("10-15 hours per week", "part-time"), ("5 to 10 hours a week", "part-time"), ("20+ hours per week", "part-time"),
                            ("40-42 hours per week", "full-time"), ("3-6 months, 2-3 hours of meetings", "unknown")):
            self.assertEqual(classify(job("Java Intern", description=text))["time"], hours, text)

    def test_internships_by_other_names(self):
        for title in ("Student Researcher, Machine Learning", "Software Engineering Industrial Placement", "Szoftverfejleszto gyakornok", "PFE 27 - Virtual ECU software"):
            self.assertNotIn("title", drop_reason(job(title)), title)

    def test_ui_ux_is_frontend(self):
        self.assertEqual(classify(job("Working Student UI/UX Design for Connected Services"))["areas"], ["Frontend"])

    def test_unpaid_dropped(self):
        self.assertIsNone(classify(job("Unpaid Software Internship")))
        self.assertIsNone(classify(job("Voluntariat - Dezvoltator web")))
        self.assertIsNone(classify(job("Python Intern", description="This internship is unpaid but offers mentoring.")))
        self.assertIsNone(classify(job("Python Intern", description="Stagiul este neremunerat.")))
        self.assertIsNotNone(classify(job("Python Intern", description="Volunteering experience is a plus.")))
        self.assertIsNotNone(classify(job("Python Intern", description="Paid internship, 2500 RON net.")))

    def test_source_level_counts_as_internship(self):
        self.assertIsNotNone(classify(job("Software Engineer", level="internship")))
        for t in ("Stage en Data Science", "Praktikum Softwareentwicklung", "Becario Desarrollo Java", "Tirocinio Sviluppo Software"):
            self.assertIsNotNone(classify(job(t)), t)

    def test_non_cs_dropped_specific_kept(self):
        self.assertIsNone(classify(job("Intern Procurement (f/m/d)")))
        self.assertIsNone(classify(job("Presales Intern (2027)")))
        self.assertIsNone(classify(job("Mechanical Engineering Intern")))
        self.assertIsNone(classify(job("IT Support Intern")))
        self.assertEqual(classify(job("Finance Data Analyst Intern"))["areas"], ["Data / AI"])

    def test_companies_in_other_alphabets_can_be_hidden(self):
        for name, company, gone in (("Яндекс", "ООО Яндекс", True), ("Яндекс LLC", "Acme LLC", False), ("Bitdefender", "BITDEFENDER SRL", True), ("Știință", "Stiinta SA", True)):
            self.assertEqual(hidden(company, [words(name)]), gone, name)

    def test_a_manager_who_is_a_trainee_gets_a_true_reason(self):
        for title, reason in (("IT Business Manager Trainee", "isn't an internship"), ("Java Developer", "doesn't say internship"), ("Senior Java Developer", "doesn't say internship")):
            self.assertIn(reason, drop_reason(job(title)))

    def test_lookalike_words(self):
        self.assertIsNone(classify(job("Communications Intern (Spring 2027)")))
        self.assertIsNone(classify(job("Business Development Intern")))
        self.assertIsNone(classify(job("Risk Advisory Intern - Technical Advisory")))
        self.assertIsNone(classify(job("Area Sales Engineer (Electronic Components) Intern")))
        self.assertIsNotNone(classify(job("Salesforce Developer Intern")))
        for t in ("Trainee Assistant Quantity Surveyor", "Electrical Apprentice", "Regional Network Management Intern"):
            self.assertIsNone(classify(job(t)), t)
        self.assertIsNotNone(classify(job("Network Engineer Intern")))
        self.assertIsNone(classify(job("Market Research Intern")))
        self.assertIsNone(classify(job("Operation Intern | Vietnam | Remote", mode="remote")))
        self.assertIsNone(classify(job("DeFi Quant Trader Intern (Credit)")))
        self.assertIsNotNone(classify(job("Research Engineer Intern (Multimodal LLM)")))
        self.assertEqual(classify(job("Java Intern", description="Spring Boot microservices"))["areas"], ["Backend"])

    def test_country_list_place(self):
        r = classify(job("Data Intern", "Remote", mode="remote", region="Albania, Austria, Belgium, Romania"))
        self.assertEqual((r["place"], r["eligible"]), ("Multiple countries", "yes"))

    def test_freehire_level_trusted_only_in_cluj(self):
        guess = dict(source="freehire", level="internship", mode="remote")
        self.assertIsNone(classify(job("Data Scientist II", "Europe", **guess)))
        self.assertIsNotNone(classify(job("Estágio em Data Science", "Europe", **guess)))
        self.assertIsNotNone(classify(job("Software Engineer", "Cluj-Napoca", **guess)))

    def test_remote_without_a_country_is_unclear(self):
        r = classify(job("Java Intern", "Remote", mode="remote"))
        self.assertEqual((r["eligible"], r["place"]), ("unclear", "Not stated"))

    def test_freehire_country_beats_region(self):
        for countries, regions, expected in ((["fr"], ["eu"], "restricted"), (["ro", "de"], ["eu"], "yes"), ([], ["eu"], "yes")):
            region = _region({"countries": countries, "regions": regions})
            self.assertEqual(classify(job("Data Intern", "", mode="remote", region=region))["eligible"], expected, countries)

    def test_areas(self):
        self.assertEqual(classify(job("Cybersecurity Internship"))["areas"], ["Cybersecurity"])
        self.assertEqual(classify(job("QA Automation Intern"))["areas"], ["QA / Testing"])
        self.assertEqual(classify(job("Embedded Software Intern"))["areas"], ["Embedded / Hardware"])
        self.assertIn("Backend", classify(job("Java Backend Intern"))["areas"])
        self.assertNotIn("Frontend", classify(job("Java Backend Intern"))["areas"])

    def test_generic_title_uses_description(self):
        self.assertIsNone(classify(job("Summer Internship 2027", description="Help our finance team with reports.")))
        r = classify(job("Summer Internship 2027", description="You will build services in Java and Spring Boot."))
        self.assertEqual(r["areas"], ["Backend"])
        self.assertIn("Java", r["tech"])

    def test_ubb_offers_default_to_software(self):
        self.assertEqual(classify(job("Garmin Internship 2026", source="ubb", level="internship"))["areas"],
                         ["Software (general)"])
        self.assertIsNone(classify(job("Garmin Internship 2026", level="internship")))  # other sources: no default

    def test_romanian_text(self):
        r = classify(job("Stagiu de practică programare", description="Program redus, 4 ore pe zi. Ai cunoștințe de SQL"))
        self.assertIsNotNone(r)
        self.assertEqual(r["time"], "part-time")

    def test_work_time(self):
        self.assertEqual(classify(job("Python Intern", description="This is a full-time role"))["time"], "full-time")
        self.assertEqual(classify(job("Python Intern", time="part-time"))["time"], "part-time")
        self.assertEqual(classify(job("Python Intern"))["time"], "unknown")

    def test_hybrid_from_text(self):
        self.assertEqual(classify(job("Python Intern", description="We build hybrid cloud platforms"))["mode"], "unknown")
        self.assertEqual(classify(job("Python Intern", description="Hybrid: 2 days in office"))["mode"], "hybrid")

    def test_language_flags(self):
        self.assertEqual(classify(job("Java Intern", description="Fluent German is required."))["langs"], ["German"])
        self.assertEqual(classify(job("Data Intern with Hungarian"))["langs"], ["Hungarian"])
        self.assertEqual(classify(job("Java Intern", description="Good English, Romanian is a plus."))["langs"], [])

    def test_a_language_with_its_level_behind_it(self):  # jito.dev, Dec 2026
        self.assertEqual(classify(job("Design Intern Web", description="Languages: Ukrainian (native) and English\n\nNice to have:\nHands-on experience"))["langs"], ["Ukrainian"])
        self.assertEqual(classify(job("Java Intern", description="English (fluent), German (native) is a plus."))["langs"], [])

    def test_the_last_day_to_apply_from_the_text(self):  # the ways real postings write it, Dec 2026
        for text, day in (("Application Closes: 20th December 2026 See full details", "2026-12-20"), ("Deadline for applications December 29, 2026", "2026-12-29"),
                          ("Deadline: 2026-12-28 23:59:59", "2026-12-28"), ("Closing date: Sunday 03 January 2027 Interview: 14 January 2027", "2027-01-03"),
                          ("Perioada de aplicare: 4 martie – 18 martie 2027", "2027-03-18"), ("Înscrieri până la 5 mai 2027", "2027-05-05"), ("Termen limită: 15.01.2027", "2027-01-15"),
                          ("Apply before: 01/07/2027", "2027-07-01"),  # or 7 January: the later one, so that no open job is lost
                          ("Round 1 closes 1 December 2026. Round 2 closes 1 March 2027", "2027-03-01"),
                          ("Deadline: January 25, 2025", ""), ("Closing window is up to 30 days", ""), ("Deadline: 31 February 2027", ""), ("You will start on 1 March 2027", "")):
            self.assertEqual(classify(job("Java Intern", description=text, posted="2026-11-10"))["deadline"], day, text)
        # sites that fill in a date two months or a year ahead know less than the text; without one there, theirs stays
        self.assertEqual(classify(job("Java Intern", description="Deadline: 2026-12-28", posted="2026-11-29", deadline="2027-01-28"))["deadline"], "2026-12-28")
        self.assertEqual(classify(job("Java Intern", posted="2026-11-29", deadline="2027-01-28"))["deadline"], "2027-01-28")

    def test_posting_language(self):
        fr = ("Nous recherchons un stagiaire pour notre équipe data. Vous travaillerez avec les données de nos clients "
              "et vous participerez à la mise en place des modèles. Le stage est basé à Paris, avec une partie du "
              "travail en remote. Vous avez une formation en informatique et vous aimez le travail en équipe. ") * 2
        en = ("We are looking for an intern to join our data team. You will work with the data of our customers and "
              "you will help us build models. The internship is based in Paris and you can work in remote. You are "
              "studying computer science and you like working in a team with our engineers. ") * 2
        ro = ("Căutăm un stagiar pentru echipa noastră de date. Vei lucra cu datele clienților și vei participa la "
              "construirea modelelor. Stagiul este în Cluj, cu posibilitate de lucru de acasă. Ai cunoștințe de "
              "programare și îți place să lucrezi în echipă cu colegii din proiect. ") * 2
        self.assertEqual(classify(job("Stage en Data Science", description=fr))["langs"], ["French"])
        self.assertEqual(classify(job("Data Science Intern", description=en))["langs"], [])
        self.assertEqual(classify(job("Data Science Intern", description=ro))["langs"], [])

    def test_text_can_open_a_job_labelled_as_another_country(self):
        cases = {
            "We are remote-first and we hire globally.": "unclear",
            "Location: Remote (Global)": "unclear",
            "Work from anywhere: fully remote, no fixed hours": "unclear",
            "Students and security researchers globally are welcome": "unclear",
            "Must be based in Europe. Work from anywhere": "unclear",
            "Work from anywhere in India": "restricted",
            "Work from anywhere for up to three weeks a year": "restricted",
            "We hire in any country where we have a legal entity": "restricted",
            "Trusted by learners worldwide": "restricted",
            "Join us from anywhere. Open to applicants ready to relocate to Poland": "restricted",
            "We hire globally. You must be located in Brazil": "restricted",
            "Work from anywhere. For students enrolled in a program in the United States": "restricted",
            "We hire globally. You need the right to work in the UK": "restricted",
        }
        for text, expected in cases.items():
            row = classify(job("Software Intern", "India", mode="remote", region="IN", description=text))
            self.assertEqual(row["eligible"], expected, text)

    def test_one_loose_word_in_the_text_does_not_make_a_job_cs(self):
        for title, text, want in (("Fundraiser Intern", "Keep our donor database up to date.", False), ("Working Student in Planning Team", "Data analysis in Excel and SQL.", False),
                                  ("Product Management Intern", "SQL, Python. You study computer science.", False), ("Summer Internship 2027", "You write software in Python.", True),
                                  ("GameDev Internship", "Java, Git and software development.", True), ("SAP Support Intern", "Help our software development teams.", True), ("Full Stack Internship", "", True), ("Digital Forensics Intern", "", True)):
            self.assertEqual(bool(classify(job(title, "Cluj-Napoca", description=text))), want, title)

    def test_pay_on_the_jobs_own_page(self):
        for text, want in (("Home Data Intern Acme 4.8 No fixed duration Unpaid Remote", "Unpaid"), ("Data Intern $20 - $30 / hourly Remote", "$20 - $30 / hourly"),
                           ("Data Intern ₹1L – ₹1.5L No equity", "₹1L – ₹1.5L"), ("Data Intern Acme. This is not an unpaid internship.", ""), ("Data Intern Acme. 10 days of unpaid leave.", ""),
                           ("Data Intern Acme Similar jobs Web Intern Unpaid", ""), ("Data Intern More jobs Acme " + "x " * 200 + "This is an unpaid internship.", "Unpaid"),
                           ("Data Intern Acme " + "x " * 200 + "We raised $5M", ""), ("Acme raised $5M. We hire.", "")):
            self.assertEqual(pay_on_page("Data Intern", text), want, text[:60])

    def test_a_title_that_names_a_far_place_is_for_people_there(self):
        anyone = "We hire people from anywhere."
        for title, region, want in (("QA Interns - Pokhara, Nepal", "NP", "restricted"), ("Support Engineer Intern (Seattle, WA)", "", "restricted"),
                                    ("Data Intern, India or Europe", "", "unclear"), ("Software Intern, OR tools", "", "unclear"), ("Data Intern", "IN", "unclear")):
            self.assertEqual(classify(job(title, region, mode="remote", region=region, description=anyone))["eligible"], want, title)

    def test_remote_eligibility(self):
        us = job("Software Intern", "United States", mode="remote")
        self.assertEqual(classify(us)["eligible"], "restricted")
        self.assertEqual(classify(us)["place"], "United States")
        anywhere = job("Software Intern", "", mode="remote", region="Worldwide")
        self.assertEqual(classify(anywhere)["eligible"], "yes")
        emea = job("Software Intern", "EMEA", mode="remote")
        self.assertEqual(classify(emea)["eligible"], "yes")
        clear = job("Software Intern", "Remote", mode="remote", description="Must be authorized to work in the US.")
        self.assertEqual(classify(clear)["eligible"], "restricted")


if __name__ == "__main__":
    unittest.main()
