from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager
import pandas as pd
import time
import re

BASE_URL = "https://www.cityu.edu.hk/hktech300/start-ups/all-start-ups"
OUTPUT_FILE = "cityu_startups_cleaned.csv"
START_PAGE = 1
PAGE_LOAD_TIMEOUT = 15
MAX_RETRIES = 2

EXCLUDED_NAMES = {
    "Start-ups",
    "Angel Fund Start-ups",
    "Seed Fund Teams",
    "Start-up Stories",
    "All Start-ups",
}

EXCLUDED_DOMAINS = [
    "cityu.edu.hk", "youtube.com", "youtu.be",
    "facebook.com", "linkedin.com", "twitter.com",
    "instagram.com", "google.com",
]

def setup_driver():

    options = webdriver.ChromeOptions()

    options.add_argument("--headless=new") # for headless run, can comment out if want to do visual debugging

    options.add_argument("--start-maximized")
    options.add_argument("--disable-blink-features=AutomationControlled")

    # disable images to speed up process
    prefs = {"profile.managed_default_content_settings.images": 2}
    options.add_experimental_option("prefs", prefs)

    # suppress noisy devtools
    options.add_argument("--log-level=3")
    
    options.add_experimental_option("excludeSwitches", ["enable-logging"])

    driver = webdriver.Chrome(
        service=Service(ChromeDriverManager().install()),
        options=options,
    )
    driver.set_page_load_timeout(30)

    return driver

def get_companies(driver):

    companies = []
    page_num = START_PAGE

    print(f"scraping page {page_num}...")
    while True:
        # building the paginated url
        if page_num == 1:
            url = BASE_URL
        else:
            url = f"{BASE_URL}?page={page_num}"

        print(f"\n[Page {page_num}] {url}")
        driver.get(url)
        #print("DEBUG page:", url)
        try:
            WebDriverWait(driver, PAGE_LOAD_TIMEOUT).until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, ".field-content a")
                )
            )
        except Exception:
            # no .field-content links found
            print(f"[Page {page_num}] No results found, pagination complete.")
            break

        link_elements = driver.find_elements(By.CSS_SELECTOR, ".field-content a")
        #TODO: maybe handle edge case where no links show up
        page_count = 0
        seen_urls_on_page = set()  # avoid double-counting same company

        for element in link_elements:
            try:
                name = element.text.strip()
                href = element.get_attribute("href")

                if (
                    name
                    and href
                    and "/start-ups/" in href
                    and "all-start-ups" not in href
                    and "start-up-stories" not in href
                    and name not in EXCLUDED_NAMES
                    and href not in seen_urls_on_page
                ):
                    companies.append({
                        "Company Name": name,
                        "CityU URL": href,
                    })
                    seen_urls_on_page.add(href)
                    page_count += 1

            except Exception as e:
                print("skip error:", e)

        print(f"[Page {page_num}] Companies found: {page_count}")
        #print("raw element:", element.text)
        if page_count == 0:
            print("[INFO] Empty page, stopping pagination.")
            break

        page_num += 1

    # deduplicate using url
    df = pd.DataFrame(companies)
    before = len(df)
    df = df.drop_duplicates(subset=["CityU URL"]).reset_index(drop=True)
    after = len(df)

    print(f"  Total extracted  : {before}")
    print(f"  After dedup      : {after}")
    
    print(f"  Duplicates       : {before - after}")

    return df

def scrape_details(driver, url):

    website = "No Info Found"
    email = "No Info Found"
    driver.get(url)
    #print("checking company page:", url)

    try:
        WebDriverWait(driver, PAGE_LOAD_TIMEOUT).until(
            EC.presence_of_element_located(
                (By.CSS_SELECTOR, "article, .node, body")
            )
        )
        time.sleep(1)
    except Exception:
        return website, email
    #might break if site layout changes
    website_selectors = [
        ".field--name-field-company-website .field__item a",
        ".field--name-field-company-website a",
    ]

    for selector in website_selectors:
        try:
            el = driver.find_element(By.CSS_SELECTOR, selector)
            href = el.get_attribute("href")
            if href and href.startswith("http"):
                website = href.strip()
                break
        except Exception as e:
            print("skip error:", e)
         #
    #fallback external link scan
    if website == "No Info Found":
        for link in driver.find_elements(By.TAG_NAME, "a"):
            try:
                href = link.get_attribute("href")
                if (
                    href
                    and href.startswith("http")
                    and not any(d in href for d in EXCLUDED_DOMAINS)
                ):
                    website = href.strip()
                    break
            except Exception as e:
                print("skip error:", e)

    #try these selectors (drupal stuff)

    email_selectors = [
        ".field--name-field-team-members-email .field__item a",
        ".field--name-field-team-members-email a",
    ]

    for selector in email_selectors:
        try:
            el = driver.find_element(By.CSS_SELECTOR, selector)
            href = el.get_attribute("href")
            if href and href.startswith("mailto:"):
                email = href.replace("mailto:", "").strip()
                break
            # for plain text
            text = el.text.strip()
            if "@" in text:
                email = text
                break
        except Exception as e:
            print("skip error:", e)

    # regex scan on visible page text
    if email == "No Info Found":
        try:
            page_text = driver.find_element(By.TAG_NAME, "body").text
            match = re.search(
                r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}",
                page_text,
            )
            if match:
                email = match.group(0)
        except Exception:
            pass

    return website, email

def process_data(driver, df):

    results = []

    total = len(df)
    print("scraping website + email from each company page")
    for i, row in df.iterrows():
        company_name = row["Company Name"]

        company_url = row["CityU URL"]
        print("now doing", i, company_name)

        # retry logic
        website = "No Info Found"

        email = "No Info Found"

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                website, email = scrape_details(driver, company_url)
                break  # success
            except Exception as e:
                print(f"   RETRY {attempt}/{MAX_RETRIES}: {e}")
                if attempt < MAX_RETRIES:
                    time.sleep(2) #using sleep here because the site sometimes loads weirdly

        #log
        print("website:", website)
        print("email", email)

        results.append({
            "Company Name": company_name,
            "CityU URL": company_url,
            "Company Website": website,
            "Email": email,
        })

    return pd.DataFrame(results)

def main():
   #main flow: get list -> visit each page -> save results
    print("  CityU HK Tech 300 — Start-up Scraper")
    start_time = time.time()

    # initialise browser
    print("\n[INIT] Launching headless Chrome...")
    driver = setup_driver()

    try:
        # scrape company listing
        company_df = get_companies(driver)

        if company_df.empty:
            print("\n[ERROR] No companies found. Exiting.")
            return

        enriched_df = process_data(driver, company_df)

        # export
        enriched_df.to_csv(OUTPUT_FILE, index=False, encoding="utf-8-sig")

        # final note
        elapsed = time.time() - start_time
        mins = int(elapsed // 60)
        secs = int(elapsed % 60)

        print(f"done, scraped {len(enriched_df)} companies")
        print(f"saved to {OUTPUT_FILE}")
#
    finally:
        driver.quit()
        print("\n[CLEANUP] Browser closed.")

if __name__ == "__main__":
    main()
