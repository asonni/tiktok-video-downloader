import sys
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .scraper import TikTokScraper, TikTokScraperError


console = Console()


@click.command()
@click.argument("url")
@click.option("-o", "--output", default=".", help="Output directory", type=click.Path())
@click.option("-f", "--filename", default=None, help="Custom filename (without extension)")
@click.option("--info", is_flag=True, help="Show video info without downloading")
@click.option("--timeout", default=30.0, help="Request timeout in seconds", type=float)
def main(url: str, output: str, filename: Optional[str], info: bool, timeout: float):
    """Download TikTok videos without watermark.

    URL can be a full TikTok URL or a short link (vm.tiktok.com).
    """
    try:
        with TikTokScraper(timeout=timeout) as scraper:
            with console.status("[bold blue]Fetching video info..."):
                video_info = scraper.get_video_info(url)

            if info:
                table = Table(title="Video Info", show_header=False)
                table.add_column("Field", style="cyan")
                table.add_column("Value")
                table.add_row("Video ID", video_info.video_id)
                table.add_row("Author", video_info.author)
                table.add_row("Description", video_info.description[:100] + "..." if len(video_info.description) > 100 else video_info.description)
                table.add_row("Duration", f"{video_info.duration}s")
                table.add_row("Resolution", f"{video_info.width}x{video_info.height}")
                table.add_row("URL", video_info.video_url[:80] + "...")
                console.print(table)
                return

            if filename:
                filename = f"{filename}.mp4"

            output_path = scraper.download_with_progress(video_info, output, filename)

            console.print(Panel(
                f"[bold green]Downloaded successfully![/bold green]\n"
                f"[dim]Author:[/dim] {video_info.author}\n"
                f"[dim]Saved to:[/dim] {output_path}",
                title="Success"
            ))

    except TikTokScraperError as e:
        console.print(f"[bold red]Error:[/bold red] {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        console.print("\n[yellow]Download cancelled[/yellow]")
        sys.exit(130)
    except Exception as e:
        console.print(f"[bold red]Unexpected error:[/bold red] {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
