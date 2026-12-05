# -*- coding: utf-8 -*-
import pandas as pd
import time
import sys
import json
from os import PathLike
from bs4 import BeautifulSoup
import requests
from urllib.parse import parse_qs, unquote
from fb_graphql_scraper.base.base_page import BasePage
from fb_graphql_scraper.pages.page_optional import PageOptional
from fb_graphql_scraper.utils.parser import RequestsParser
from fb_graphql_scraper.utils.locator import *
from fb_graphql_scraper.utils.utils import *

class FacebookSettings:
    """Browser setup and per-run state shared by the timeline readers."""

    profile_picture = None

    def __init__(self, fb_account: str = None, fb_pwd: str = None, driver_path: str = None, open_browser: bool = False):
        super().__init__()
        self.fb_account = fb_account
        self.fb_pwd = fb_pwd
        self.driver_path = driver_path
        self._set_spider(
            driver_path=driver_path, 
            open_browser=open_browser
        )
        self._set_container()
        self._set_stop_point()

    def _set_spider(self, driver_path, open_browser):
        """Description: Auto login account or click "X" button to continue,
        but some accounts cannot display info if you don't login account
        Args: url (str): target user which you want to collect data."""
        self.base_page = BasePage(
            driver_path=driver_path, 
            open_browser=open_browser
        )
        self.page_optional = PageOptional(
            driver=self.base_page.driver,
            fb_account=self.fb_account,
            fb_pwd=self.fb_pwd
        )
        time.sleep(3)
        self.requests_parser = RequestsParser(driver=self.page_optional.driver)

    def _set_container(self):
        self.post_id_list = []
        self.reaction_count_list = []
        self.profile_feed = []
        self.profile_picture = None
        self.res = {
            "post_caption": [],
            "post_date": [],
            "post_likes": [],
            "comment_share_type": [],
            "comment_share_value": []
        }

    def _set_stop_point(self):
        self.pre_diff_days = float("-inf")
        self.counts_of_same_diff_days = 0


class FacebookGraphqlScraper(FacebookSettings):
    """Read profile metadata and timeline posts using one Chrome session."""

    def __init__(self, fb_account: str = None, fb_pwd: str = None,
                 driver_path: str = None, open_browser: bool = False):
        super().__init__(fb_account=fb_account, fb_pwd=fb_pwd,
                         driver_path=driver_path, open_browser=open_browser)
        self._closed = False

    def close(self):
        """Quit this scraper's browser. Repeated calls are safe."""
        if not self._closed:
            self.page_optional.quit_driver()
            self._closed = True

    def __enter__(self):
        if self._closed:
            raise RuntimeError("This scraper has already closed its browser")
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def check_progress(self, days_limit: int = 61, display_progress:bool=True):
        """Check the published date of collected posts"""
        driver_requests = self.page_optional.driver.requests
        tmp_creation_array = []
        # 取得當前頁面最底部貼文
        for i in range(len(driver_requests)-1, -1, -1):
            req = driver_requests[i]
            req_response, req_url = req.response, req.url
            body_out = self.requests_parser.get_graphql_body_content(
                req_response=req_response, req_url=req_url)

            if body_out:
                for each_body in body_out:
                    json_data = json.loads(each_body)
                    try:
                        
                        each_res = json_data['data']['node'].copy()
                        each_feedback = find_feedback_with_subscription_target_id(
                            each_res)
                        if each_feedback:
                            creation_time = find_creation(json_data)
                            tmp_creation_array.append(int(creation_time))
                    except Exception as e: # 可以直接略過, 表示此graphql內容並非貼文
                        pass
        if not tmp_creation_array:
            if display_progress:
                print("No post timestamp parsed in current progress check.")
            return False
        diff_days = days_difference_from_now(
            tmp_creation_array=tmp_creation_array)
        if self.pre_diff_days == diff_days:
            self.counts_of_same_diff_days += 1
        else:
            self.counts_of_same_diff_days = 0
        self.pre_diff_days = max(diff_days, self.pre_diff_days)
        if display_progress:
            print(f"To access posts acquired within the past {self.pre_diff_days} days.") # 已取得n日內貼文
        return is_date_exceed_limit(max_days_ago=diff_days, days_limit=days_limit)
    
    def get_profile_feed(self, dict_in:dict={"data-pagelet": "ProfileTilesFeed_0"}):
        time.sleep(2)
        page_source = (self.page_optional.driver.page_source)
        soup = BeautifulSoup(page_source, "html.parser")
        target_div = soup.find("div", dict_in)
        return [str(text) for text in target_div.find_all(string=True)[2:]] if target_div else []

    def get_profile_picture(self):
        """Reuse the html already loaded by selenium to get the main profile picture."""
        try:
            return extract_profile_picture(html=self.page_optional.driver.page_source)
        except Exception:
            print("Collect profile picture failed, profile picture will be None.")
            return None

    def get_plugin_page_followers(self, fb_username_or_userid):
        """透過嵌入式貼文取得粉絲專頁追蹤人數"""
        plugin_page_url = f"https://www.facebook.com/plugins/page.php?href=https%3A%2F%2Fwww.facebook.com%2F{fb_username_or_userid}&tabs=timeline&width=340&height=500&small_header=false&adapt_container_width=true&hide_cover=false&show_facepile=true&appId&locale=en_us"
        plugin_response = requests.get(url=plugin_page_url, timeout=15)
        plugin_response.raise_for_status()
        plugin_soup = BeautifulSoup(plugin_response.text, "html.parser")
        plugin_soup = plugin_soup.find("div", class_="_1drq")
        if not plugin_soup:
            return plugin_soup
        return plugin_soup.text
    
    def format_data(self, res_in, fb_username_or_userid, new_reactions):
        if not res_in:
            return []
        final_res = pd.json_normalize(res_in)
        row_count = len(final_res)
        final_res['context'] = (self.requests_parser.context_list + [None] * row_count)[:row_count]
        final_res['username_or_userid'] = fb_username_or_userid
        final_res['owing_profile'] = (self.requests_parser.owning_profile + [None] * row_count)[:row_count]
        final_res['sub_reactions'] = (new_reactions + [{}] * row_count)[:row_count]
        final_res['post_url'] = "https://www.facebook.com/" + final_res['post_id']
        final_res['time'] = (self.requests_parser.creation_list + [None] * row_count)[:row_count]
        final_res['published_date'] = pd.to_datetime(final_res['time'], unit='s', errors='coerce')
        final_res['published_date2'] = final_res['published_date'].dt.strftime('%Y-%m-%d')
        final_res = final_res[[
            'post_id',
            'post_url',
            'username_or_userid',
            'owing_profile',
            'published_date',
            'published_date2',
            'time',
            'reaction_count.count',
            'comment_rendering_instance.comments.total_count',
            'share_count.count',
            'sub_reactions',
            'context',
            'video_view_count',
        ]].to_dict(orient="records")
        filtered_post_id = []
        filtered_data = []
        for each_data in list(final_res):
            if each_data["post_id"] not in filtered_post_id:
                filtered_data.append(each_data)
                filtered_post_id.append(each_data["post_id"])
        return filtered_data

    def process_reactions(self, res_in):
        reactions_out = []
        for each_res in res_in:
            each_reactions = each_res['top_reactions']['edges']
            processed_reactions = self.requests_parser.process_reactions(
                reactions_in=each_reactions)
            reactions_out.append(processed_reactions)
        return reactions_out
    
    def get_init_payload(self):
        requests_list = self.page_optional.driver.requests
        for req in requests_list:
            if req.url != "https://www.facebook.com/api/graphql/":
                continue
            if not req.body:
                continue
            try:
                payload = req.body.decode("utf-8")
                first_payload = self.requests_parser.extract_first_payload(payload=payload)
                payload_variables = first_payload.get("variables") or {}
                if payload_variables.get("id") and first_payload.get("doc_id"):
                    return first_payload
            except Exception:
                # Some graphql requests do not contain target payload schema.
                continue
        return None


    def get_user_posts(
        self,
        fb_username_or_userid: str,
        days_limit: int | None = None,
        display_progress: bool = True,
        *,
        mode: str = "legacy",
        after: str | None = None,
        before: str | None = None,
        workers: int | None = None,
        output_file: str | PathLike | None = None,
        strategy: str | None = None,
        partitions: int | None = None,
        dynamic: bool | None = None,
        page_factory=None,
    ) -> dict:
        """Get a timeline for a username or numeric profile ID.

        Legacy accepts a day limit (default 61). Turbo accepts YYYYMMDD dates
        in Asia/Taipei and covers [after, before). Omit after for one page.
        A range uses two workers by default. Each worker follows its own
        cursor at a fixed upper bound.

        For a custom public reader, pass page_factory(profile), which returns
        a callable accepting before_time and cursor as keyword arguments.
        The factory is bound once per run. The browser still supplies profile
        metadata. Turbo writes output_file only after the run succeeds.

        Both modes return the feed in the top-level posts list.
        """
        if mode == "legacy":
            if any(value is not None for value in (after, before, workers, output_file,
                                                    strategy, partitions, dynamic, page_factory)):
                raise ValueError("after, before, workers, output_file, strategy, partitions, dynamic and page_factory require turbo mode")
            return self._get_legacy_posts(fb_username_or_userid, 61 if days_limit is None else days_limit,
                                          display_progress)
        if mode not in ("turbo", "tubo"):
            raise ValueError("mode must be 'legacy' or 'turbo'")
        if days_limit is not None:
            raise ValueError("days_limit is a legacy option; use after and before in turbo mode")
        from .turbo.runner import run_turbo
        return run_turbo(self, fb_username_or_userid, after=after, before=before, workers=workers,
                         output_file=output_file, strategy=strategy, partitions=partitions,
                         dynamic=dynamic, display_progress=display_progress, page_factory=page_factory)

    def _collect_profile(self, fb_username_or_userid, display_progress=True):
        selectors = [{"class": "xieb3on"}, {"data-pagelet": "ProfileTilesFeed_0"}]
        if self.fb_account is not None:
            selectors.reverse()
        profile_feed = []
        for selector in selectors:
            try:
                profile_feed = self.get_profile_feed(dict_in=selector)
            except Exception:
                continue
            if profile_feed:
                break
        if not profile_feed and display_progress:
            print("No profile text found on the current page.", file=sys.stderr)
        if "Page" in profile_feed:
            try:
                followers = self.get_plugin_page_followers(fb_username_or_userid=fb_username_or_userid)
            except requests.RequestException:
                followers = None
            if followers:
                profile_feed.append(followers)
        self.profile_picture = self.get_profile_picture()
        return profile_feed

    def _get_legacy_posts(self, fb_username_or_userid, days_limit, display_progress):
        url = f"https://www.facebook.com/{fb_username_or_userid}?locale=en_us" # 建立完整user連結
        self.page_optional.load_next_page(url=url, clear_limit=20)# driver 跳至該連結
        # self.page_optional.load_next_page(url=url, clear_limit=20)# 徹底清除requests避免參雜上一用戶資料
        self.requests_parser._clean_res() # 清空所有用於儲存結果的array
        self._set_container() # 清空用於儲存貼文資訊的array
        self._set_stop_point() # 設置/重置停止條件 | 停止條件: 瀏覽器無法往下取得更多貼文(n次) or 已取得目標天數內貼文

        # If you did not login, click X button
        if self.fb_account == None:
            time.sleep(5)
            # Popup may show more than once in headless mode.
            for _ in range(2):
                self.page_optional.click_reject_login_button()
                time.sleep(2)
            time.sleep(3)
            init_payload = None

            for _ in range(3):
                self.page_optional.scroll_window_with_parameter("8000")
            for _ in range(60):
                init_payload = self.get_init_payload()
                if init_payload:
                    payload_variables = init_payload.get("variables")
                    user_id = str(payload_variables["id"])
                    doc_id = str(init_payload.get("doc_id"))
                    self.init_cursor = init_payload.get('variables').get('cursor')
                    self.init_variables = payload_variables
                    print("Collect posts wihout loggin in.")
                    break
                print("Wait 1 second to load page")
                self.page_optional.scroll_window_with_parameter("1000")
                time.sleep(1)

            if not init_payload:
                raise RuntimeError(
                    "Failed to extract initial graphql payload. "
                    "Please retry or set open_browser=True for diagnostics."
                )

        profile_feed = self._collect_profile(fb_username_or_userid, display_progress)

        # collect data without login  
        if self.fb_account == None:
            res = self.requests_flow(doc_id = doc_id, fb_username_or_userid=user_id, days_limit=days_limit, profile_feed=profile_feed, display_progress=display_progress)
            return res

        # Scroll page
        # print("-------------------- Another execute process is started.......... --------------------")
        counts_of_round = 0
        for _ in range(1000): # max rounds of scrolling page
            self.page_optional.scroll_window()
            if counts_of_round >= 5:  # Check progress every 5 times you scroll the page
                if display_progress:
                    print("Check spider progress..")
                if self.check_progress(days_limit=days_limit,display_progress=display_progress):
                    break
                # If you find that the published dates 
                # of the collected posts are on the same day five times in a row, 
                # it may mean that the page has scrolled to the bottom.
                elif self.counts_of_same_diff_days >= 5:
                    break
                else:
                    counts_of_round = 0

            counts_of_round += 1
            pause(0.7)

        # Collect data, extract graphql from driver requests.
        driver_requests = self.page_optional.driver.requests
        for req in driver_requests:
            req_response, req_url = req.response, req.url
            body_out = self.requests_parser.get_graphql_body_content(
                req_response=req_response, req_url=req_url)
            if body_out:
                self.requests_parser.parse_body(body_content=body_out)
        res_out = self.requests_parser.collect_posts()
        new_reactions = self.process_reactions(res_in=res_out)

        # 建立result
        final_res = self.format_data(
            res_in=res_out, 
            fb_username_or_userid=fb_username_or_userid, 
            new_reactions=new_reactions
        )
        return {
            "fb_username_or_userid": fb_username_or_userid,
            "profile": profile_feed,
            "profile_picture": self.profile_picture,
            "posts": final_res,
        }
        
    def _build_payload_from_browser(self, doc_id, user_id, before_time, cursor):
        """Reuse the variables captured from the browser so newly required variables are never missed."""
        variables = dict(self.init_variables)
        variables["beforeTime"] = before_time
        variables["cursor"] = cursor
        variables["id"] = user_id
        return {"variables": json.dumps(variables), "doc_id": doc_id}

    @staticmethod
    def _get_graphql_error(body_content):
        """Return the first graphql error message in the response, or None."""
        for each_body in body_content:
            try:
                errors = json.loads(each_body).get("errors")
            except (ValueError, AttributeError):
                continue
            if errors:
                return errors[0].get("message") or str(errors[0])
        return None

    @staticmethod
    def _filter_posts_by_days(posts, days_limit):
        """Drop posts older than days_limit, using the same UTC-date rule as compare_timestamp."""
        past_date = datetime.utcnow().date() - timedelta(days=days_limit)
        return [
            each_post for each_post in posts
            if each_post.get("time") is None
            or datetime.utcfromtimestamp(int(each_post["time"])).date() >= past_date
        ]

    def requests_flow(self, doc_id:str, fb_username_or_userid:str, days_limit:int, profile_feed:list, display_progress=True):
        """
        Fetch more posts from a user's Facebook profile using the requests module.

        Flow:
            1. Get the document ID of the target Facebook profile.
            2. Use the requests module to fetch data from the profile.
            3. Continuously fetch data by checking for new posts until the specified days limit is reached.

        Args:
            doc_id (str): The document ID of the target Facebook account.
            fb_username_or_userid (str): The Facebook username or user ID of the target account.
            days_limit (int): The number of days for which to fetch posts (limits the time range of retrieved posts).
            profile_feed (list): A list containing the posts retrieved from the target profile.

        Helper Functions:
            1. get_before_time:
                Retrieves Facebook posts from a specified time period before the current date.

            2. get_payload:
                Prepares the payload for the next round of requests to the server.

            3. get_next_page_status:
                Checks whether the target Facebook user has more posts available for retrieval.

            4. compare_timestamp:
                Verifies whether a retrieved post falls within the specified time period for collection.
        """

        url = "https://www.facebook.com/api/graphql/"
        before_time = get_before_time()
        loop_limit = 5000
        is_first_time = True
        no_creation_rounds = 0
        # Extract data
        for i in range(loop_limit):
            if is_first_time:
                print(f"is_first_time:")
                payload_in = self._build_payload_from_browser(
                    doc_id=doc_id,
                    user_id=fb_username_or_userid,
                    before_time=before_time,
                    cursor=self.init_cursor
                )
                is_first_time = False
                
                
            # if not the first tiime send request, use function 'get_next_payload' for extracting end cursor to scrape next round
            elif not is_first_time:
                next_cursor = get_next_cursor(body_content_in=body_content)
                if display_progress:
                    print("Following the next timeline cursor.")
                payload_in = self._build_payload_from_browser(
                    doc_id=doc_id,
                    user_id=fb_username_or_userid,
                    before_time=before_time, # input before_time
                    cursor=next_cursor
                )
            response = requests.post(
                url=url, 
                data=payload_in,
            )
            body = response.content
            decoded_body = body.decode("utf-8")
            body_content = decoded_body.split("\n")
            graphql_error = self._get_graphql_error(body_content)
            if graphql_error:
                print(f"Graphql request failed (HTTP {response.status_code}): {graphql_error}")
                break
            pre_creation_len = len(self.requests_parser.creation_list)
            self.requests_parser.parse_body(body_content=body_content)
            latest_creation_time = None
            new_creation_list = self.requests_parser.creation_list[pre_creation_len:]
            if new_creation_list:
                latest_creation_time = new_creation_list[-1]
            elif self.requests_parser.creation_list:
                latest_creation_time = self.requests_parser.creation_list[-1]

            # Check progress
            next_page_status = get_next_page_status(body_content=body_content)
            try:
                print(f"Latest creation time: {latest_creation_time}")
                print(f"Next page status: {next_page_status}")
            except Exception as e:
                print(f"Error occurred while printing latest creation time: {e}")
                print(f"Latest creation time: {latest_creation_time}")
                print(f"Next page status: {next_page_status}")
            if latest_creation_time is not None:
                before_time = str(latest_creation_time)
                no_creation_rounds = 0
            else:
                no_creation_rounds += 1
                if display_progress:
                    print("No creation_time parsed from current graphql response; retrying next page.")

            if not next_page_status:
                print("There are no more posts.")
                break

            if no_creation_rounds >= 5:
                print("Unable to parse post timestamps for multiple rounds, stop scraping early.")
                break
            
            # date_object = int(datetime.strptime(before_time, "%Y-%m-%d"))
            if latest_creation_time is not None and compare_timestamp(timestamp=int(before_time), days_limit=days_limit, display_progress=display_progress):
                print(f"The scraper has successfully retrieved posts from the past {str(days_limit)} days.")
                break

        res_out = self.requests_parser.collect_posts()
        new_reactions = self.process_reactions(res_in=res_out)
        # create result
        final_res = self.format_data(
            res_in=res_out, 
            fb_username_or_userid=fb_username_or_userid, 
            new_reactions=new_reactions
        )
        final_res = self._filter_posts_by_days(final_res, days_limit)
        return {
            "fb_username_or_userid": fb_username_or_userid,
            "profile": profile_feed,
            "profile_picture": self.profile_picture,
            "posts": final_res,
        }