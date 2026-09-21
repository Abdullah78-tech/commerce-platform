import logging

LOGGER = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    LOGGER.info("Worker foundation is ready; no jobs are registered")


if __name__ == "__main__":
    main()
