import logging
import sys
from typing import Optional

import click
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.progress import BarColumn, DownloadColumn, Progress, TransferSpeedColumn
from rich.table import Table

from .scraper import VideoScraper, ScraperError, VideoInfo


console = Console()


@click.command()
@click.argument("url")
@click.option("-o", "--output", default=".", help="Output directory", type=click.Path())
@click.option("-f", "--filename", default=None, help="Custom filename (without extension)")
@click.option("--info", is_flag=True, help="Show video info without downloading")
@click.option("--timeout", default=30.0, help="Request timeout in seconds", type=float)
def main(url: str, output: str, filename: Optional[str], info: bool, timeout: float):
    """Download videos from TikTok, without the watermark, and from Facebook and Instagram.

    URL can be a full link, or a short one copied from the app.
    """
    # Without a handler, Python would print log messages across the progress bar.
    logging.getLogger("downloader").addHandler(logging.NullHandler())
    try:
        with VideoScraper(timeout=timeout) as scraper:
            if info:
                with console.status("[bold blue]Fetching video info..."):
                    details = scraper.get_video_info(url)
                console.print(_info_table(details))
                return

            with Progress(
                "[progress.description]{task.description}",
                BarColumn(),
                "[progress.percentage]{task.percentage:>3.0f}%",
                DownloadColumn(),
                TransferSpeedColumn(),
                console=console,
            ) as progress:
                task = progress.add_task("Downloading", total=None)
                video = scraper.download(
                    url,
                    output,
                    f"{filename}.mp4" if filename else None,
                    on_progress=lambda done, total: progress.update(
                        task, completed=done, total=total
                    ),
                )

            console.print(Panel(
                f"[bold green]Downloaded successfully![/bold green]\n"
                f"[dim]Author:[/dim] {escape(video.info.author)}\n"
                f"[dim]Saved to:[/dim] {escape(str(video.path))}",
                title="Success"
            ))

    except ScraperError as e:
        console.print(f"[bold red]Error:[/bold red] {escape(str(e))}")
        sys.exit(1)
    except KeyboardInterrupt:
        console.print("\n[yellow]Download cancelled[/yellow]")
        sys.exit(130)
    except Exception as e:
        console.print(f"[bold red]Unexpected error:[/bold red] {escape(str(e))}")
        sys.exit(1)


def _info_table(info: VideoInfo) -> Table:
    description = info.description
    if len(description) > 100:
        description = description[:100] + "..."

    table = Table(title="Video Info", show_header=False)
    table.add_column("Field", style="cyan")
    table.add_column("Value")
    table.add_row("Video ID", info.video_id)
    table.add_row("Author", escape(info.author))
    table.add_row("Description", escape(description))
    table.add_row("Duration", f"{info.duration}s")
    size = f"{info.width}x{info.height}" if info.width and info.height else "unknown"
    table.add_row("Resolution", size)
    table.add_row("URL", escape(info.video_url[:80] + "..."))
    return table


if __name__ == "__main__":
    main()
