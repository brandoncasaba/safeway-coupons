from pathlib import Path
from typing import Optional

from .accounts import Account
from .client import SafewayClient
from .email import email_clip_results, email_error
from .errors import ClipError, Error, TooManyClipErrors
from .job_log import job_event
from .models import Offer, OfferStatus
from .utils import yield_delay

CLIP_ERROR_MAX = 5


class SafewayCoupons:
    def __init__(
        self,
        send_email: bool = True,
        no_email_on_zero: bool = False,
        sendmail: Optional[list[str]] = None,
        debug_level: int = 0,
        debug_dir: Optional[Path] = None,
        sleep_level: int = 0,
        dry_run: bool = False,
        max_clip_count: int = 0,
        max_clip_errors: int = CLIP_ERROR_MAX,
        interactive_sign_in: bool = False,
    ) -> None:
        self.send_email = send_email
        self.no_email_on_zero = no_email_on_zero
        self.sendmail = sendmail or ["/usr/sbin/sendmail"]
        self.debug_level = debug_level
        self.debug_dir = debug_dir
        self.sleep_level = sleep_level
        self.dry_run = dry_run
        self.max_clip_count = max_clip_count
        self.max_clip_errors = max_clip_errors
        self.interactive_sign_in = interactive_sign_in

    def clip_for_account(self, account: Account) -> None:
        offered: Optional[int] = None
        eligible: Optional[int] = None
        clipped_offers: list[Offer] = []
        clip_errors: list[ClipError] = []
        job_event("coupon_account_start")
        try:
            swy = SafewayClient(
                account, self.interactive_sign_in, self.debug_dir
            )
            offers = swy.get_offers()
            offered = len(offers)
            unclipped_offers = [
                o for o in offers if o.status == OfferStatus.Unclipped
            ]
            eligible = len(unclipped_offers)
            rjust_size = len(str(len(unclipped_offers)))
            for i, offer in enumerate(
                yield_delay(
                    unclipped_offers, self.sleep_level, self.debug_level
                )
            ):
                progress_count = (
                    f"({str(i + 1).rjust(rjust_size, ' ')}"
                    f"/{len(unclipped_offers)}) "
                )
                try:
                    if not self.dry_run:
                        swy.clip(offer)
                    print(f"{progress_count} Clipped {offer}")
                    clipped_offers.append(offer)
                    if (
                        self.max_clip_count
                        and len(clipped_offers) >= self.max_clip_count
                    ):
                        print(
                            "Clip maximum count of "
                            f"{self.max_clip_count} reached"
                        )
                        break
                except ClipError as e:
                    print(f"{progress_count} {e}")
                    clip_errors.append(e)
                    if (
                        self.max_clip_errors
                        and len(clip_errors) >= self.max_clip_errors
                    ):
                        raise TooManyClipErrors(
                            e,
                            clipped_offers=clipped_offers,
                            errors=clip_errors,
                        )

            print(f"Clipped {len(clipped_offers)} coupons")
            send_email = self.send_email and not self.dry_run
            if self.no_email_on_zero and not clipped_offers:
                send_email = False
            email_clip_results(
                self.sendmail,
                account,
                clipped_offers,
                error=None,
                clip_errors=clip_errors,
                debug_level=self.debug_level,
                send_email=send_email,
                highlight_keywords_price=account.highlight_keywords_price,
                highlight_keywords_name=account.highlight_keywords_name,
            )
        except Error as e:
            email_error(
                self.sendmail,
                account,
                error=e,
                debug_level=self.debug_level,
                send_email=self.send_email and not self.dry_run,
            )
            raise
        finally:
            clipped = 0 if self.dry_run else len(clipped_offers)
            job_event(
                "coupon_summary",
                offered=offered if offered is not None else "unknown",
                eligible=eligible if eligible is not None else "unknown",
                clipped=clipped,
                remaining=(
                    eligible - clipped if eligible is not None else "unknown"
                ),
                clip_errors=len(clip_errors),
                dry_run=int(self.dry_run),
            )
