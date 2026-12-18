from setuptools import find_packages, setup

setup(
    name="catbot_supervisor",
    version="0.1.0",
    packages=find_packages(),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/catbot_supervisor"]),
        ("share/catbot_supervisor", ["package.xml"]),
    ],
    python_requires=">=3.10",
    install_requires=[],
    zip_safe=False,
    maintainer="Catbot",
    maintainer_email="hiroto125takeuchi@gmail.com",
    description=(
        "Shared supervisor core: mode/gate logic, jobs, health, heartbeat recovery"
    ),
    license="MIT",
)
