workspace "understander" "Architecture of understander." {

    model {
        !impliedRelationships false

        teamMember = person "Team member" "Writes requirements, decisions and specifications and queries the documents."

        obsidian = softwareSystem "Obsidian" "Editor for the Markdown documents of the project." "External"
        aiAgent = softwareSystem "AI agent" "Writes documents on behalf of a person and queries the documents." "External"
        plugin = softwareSystem "Plugin documentation-workflow" "Sets up the documentation process in a project and creates diagrams of the documents." "External"
        projectDocs = softwareSystem "Project documentation" "Working copy with Markdown documents, understander.yml and team commands." "External"

        understander = softwareSystem "understander" "Reads the documents of a project, checks rules, answers questions and visualizes relationships." {
            cli = container "understander" "Runs the commands in the terminal." "Python console application, pyoxigraph" {
                start = component "start" "Entry point of understander and understander-mcp. Loads pyoxigraph and starts cli or mcp. On Windows, it reports a missing Visual C++ Redistributable." "Python module"
                project = component "project" "Finds understander.yml, checks paths in the project folder and reads the language." "Python module, PyYAML"
                cliModule = component "cli" "Takes commands and options and prints the results in terminal and pipe, with one module per command." "Python package, argparse"
                core = component "core" "Does the work of the commands that the CLI and understander-mcp share and builds the JSON of the results." "Python module"
                config = component "config" "Reads and checks understander.yml." "Python module, PyYAML"
                i18n = component "i18n" "Sets the language of the call and translates the texts with the catalogs of the package." "Python module, gettext"
                extract = component "extract" "Splits files into front matter, sections, blocks, inline fields and links." "Python module"
                graph = component "graph" "Resolves links, builds triples and runs queries." "Python module, pyoxigraph"
                cache = component "cache" "Saves and loads the graph and the index, detects an outdated state and preselects rows for search with the full-text index." "Python module, SQLite"
                rules = component "rules" "Evaluates the rule types as queries." "Python module"
                views = component "views" "Answers about, why, what-if and path." "Python module"
                reports = component "reports" "Answers list, tags, search and stats." "Python module"
                status = component "status" "Answers status with conflicts, replaced documents and cycles." "Python module"
                visualize = component "visualize" "Selects views and writes Mermaid and DOT." "Python module"
                commands = component "commands" "Reads and checks the team commands." "Python module"
                agents = component "agents" "Writes the skill for AI agents." "Python module"
            }
            mcp = container "understander-mcp" "Offers each command except join, create-folders and teach-agents as an MCP tool. Runs read and explain itself and keeps the graph in memory for SPARQL queries and team commands." "Python console application, MCP SDK"
            queryProcess = container "Query process" "Runs one tool call of understander-mcp with a time limit and ends afterwards." "Python child process, module query_process, pyoxigraph"
            localCache = container "Local cache" "Holds the graph and the index of the last read." "Folder .understander/local, Turtle and SQLite" "Store"
        }

        # Context
        teamMember -> obsidian "Writes and reads documents in"
        teamMember -> aiAgent "Assigns work on documents to"
        teamMember -> understander "Checks documents and queries them with"
        aiAgent -> understander "Queries and checks documents with"
        aiAgent -> projectDocs "Writes documents in"
        plugin -> understander "Reads the configuration and creates diagrams with"
        obsidian -> projectDocs "Saves Markdown files in"
        understander -> projectDocs "Reads documents, configuration and team commands from"

        # Containers
        teamMember -> cli "Runs commands with" "Terminal"
        aiAgent -> mcp "Calls commands as tools" "MCP over stdio"
        aiAgent -> cli "Runs read and check after changes with" "Shell"
        plugin -> cli "Calls explain and visualize" "Process call, JSON, Mermaid and DOT"
        cli -> projectDocs "Reads documents, configuration and team commands, creates configuration and skill in" "File system"
        cli -> localCache "Writes and reads graph and index in" "File system, Turtle and SQLite"
        mcp -> projectDocs "Reads documents, configuration and team commands from" "File system"
        mcp -> localCache "Reads graph and index and reloads the graph after read from" "File system, Turtle and SQLite"
        mcp -> queryProcess "Starts for each tool call except read and explain" "Child process, stdin and stdout"
        queryProcess -> projectDocs "Reads understander.yml from" "File system"
        queryProcess -> localCache "Reads graph and index from" "File system, Turtle and SQLite"

        # Components of the CLI
        teamMember -> start "Runs commands with" "Terminal"
        start -> cliModule "Starts after loading pyoxigraph"
        start -> project "Reads the language for the message about pyoxigraph with"
        cliModule -> project "Reads the language from understander.yml with"
        cliModule -> i18n "Sets the language from understander.yml with"
        cliModule -> core "Reads and checks the project and runs the commands with"
        core -> config "Loads the configuration with"
        core -> graph "Has documents read and queries run by"
        core -> cache "Checks the state, saves and loads the graph with"
        core -> rules "Determines findings with"
        core -> views "Answers about, why, what-if and path with"
        core -> reports "Answers list, tags, search and stats with"
        core -> status "Answers status with"
        core -> visualize "Creates diagrams with"
        cliModule -> commands "Reads the team commands with"
        cliModule -> agents "Writes the skill with"
        cliModule -> projectDocs "Creates understander.yml in" "File system"
        graph -> extract "Has files split by"
        graph -> config "Reads types and relations from"
        rules -> graph "Runs rule queries with"
        views -> graph "Runs path queries with"
        visualize -> views "Uses the model of the graph and the trees of why and what-if from"
        reports -> views "Uses the model of the graph from"
        status -> reports "Uses the list of documents from"
        status -> views "Uses the model of the graph and the paths of path from"
        cache -> graph "Writes and loads the graph as Turtle with"
        agents -> config "Reads document types, block types and relations from"
        config -> project "Checks paths in the project folder with"
        extract -> project "Checks paths in the project folder with"
        cache -> project "Checks paths in the project folder with"
        project -> projectDocs "Reads language from understander.yml in" "File system"
        config -> projectDocs "Reads understander.yml from" "File system"
        extract -> projectDocs "Reads Markdown files from" "File system"
        commands -> projectDocs "Reads .understander/commands from" "File system"
        agents -> projectDocs "Writes .agents/skills/understander in" "File system"
        cache -> localCache "Writes and reads graph.ttl and index.sqlite in" "File system, Turtle and SQLite"

        workstation = deploymentEnvironment "Workstation" {
            deploymentNode "PyPI" "Python Package Index, the public package source for Python." "pypi.org" {
                packageSource = infrastructureNode "Package understander" "Delivers wheel and source archive of each published version." "PyPI"
            }
            deploymentNode "Computer of a team member" "Computer on which the team member works." "macOS or Windows 11" {
                deploymentNode "pipx environment" "Own Python environment for understander." "Python 3.11 or later, on Windows with an ARM processor 3.12 or later, pipx" {
                    pipx = infrastructureNode "pipx" "Installs and upgrades understander with its dependencies." "pipx"
                    containerInstance cli
                    containerInstance mcp
                    containerInstance queryProcess
                }
                deploymentNode "Working copy of the project" "Git working copy with the documents of the team." "File system" {
                    softwareSystemInstance projectDocs
                    containerInstance localCache
                }
                deploymentNode "Applications" "Applications the team member works with." "Desktop" {
                    softwareSystemInstance obsidian
                    softwareSystemInstance aiAgent
                }
            }
            pipx -> packageSource "Downloads understander and its dependencies" "HTTPS"
        }
    }

    views {
        systemContext understander "Context" {
            title "[System Context] understander"
            description "The system context diagram of understander."
            include teamMember understander obsidian aiAgent plugin projectDocs
            autolayout lr
        }

        container understander "Container" {
            title "[Container] understander"
            description "The container diagram of understander."
            include *
            autolayout lr 250 120
        }

        component cli "Components" {
            title "[Component] understander - CLI"
            description "The modules of the Python package. cli also formats the results with views, reports, status and visualize. understander-mcp uses core and the modules behind it with mcp and tools, the query process with tools and query_process."
            include *
            autolayout lr 200 60
        }

        deployment understander workstation "Deployment" {
            title "[Deployment] understander - Workstation"
            description "Installation from PyPI on the computer of a team member."
            include *
            autolayout tb 200 150
        }

        styles {
            element "Person" {
                shape person
                background #08427b
                color #ffffff
            }
            element "Software System" {
                background #1168bd
                color #ffffff
            }
            element "Container" {
                background #438dd5
                color #ffffff
            }
            element "Component" {
                background #85bbf0
                color #000000
            }
            element "External" {
                background #999999
                color #ffffff
            }
            element "Store" {
                shape cylinder
            }
            element "Infrastructure Node" {
                background #ffffff
                color #000000
            }
        }
    }
}
