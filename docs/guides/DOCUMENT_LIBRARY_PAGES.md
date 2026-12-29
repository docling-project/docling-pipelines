# Document Library Pages

In the web UI you can browse document libraries and document sets, describe them, and ask questions about the documents in a library.
For the REST API, see the [Document Libraries User Guide](USER_GUIDE_DOCUMENT_LIBRARIES.md).

## Find a library or a document set

Open a project. Its page has three tabs:

- **Flows** lists the flows of the project.
- **Document sets** lists the sets that these flows wrote. A flow with a Document Set operator creates them. You cannot create them here.
- **Document libraries** lists the libraries of the project.

The address of the page names the open tab, so you can share a link to it.

To create a library in the project, open **Document libraries**, select **New library** and enter a name. The name starts with a letter and has 3 to 128 letters, digits, spaces or underscores.

On the page of a library or a set, select the project at the top left to go back to the list.

A library that was created through the REST API without a project is not listed in the UI.

## Document library page

The page shows the purpose and sizes of the library, a chart of its ten largest document sets, and a table of all its sets.

- Select the plus or the pencil next to a value to add or change it.
- Select **Add document sets** to add one or more sets of the project.
- Select rows in the table and then **Remove** to take sets out of the library. The sets themselves are kept.

The info button at the top right opens **About this asset**, with the description, size, tags and creator.
The size is a dash when the library also holds a set that no flow of this project wrote.

**Retrieval of access control list** is **Unknown** when nothing is recorded for the set. This does not mean that the set is open to everyone.

## Document set page

- **Ingestion, transformation, and curation** shows where the documents came from, the flows that processed them, and where the results were stored. Each flow shows its latest run. A flow or run that was deleted is shown without a link. **Output** lists the vector indexes and the entity tables that these runs wrote.
- **Document libraries** lists the libraries of the project that contain the set.
- **Details** holds the data card, where you can record curator, purpose, summary, language and collection criteria. See [Document Set Data Card](DOCUMENT_SET_DATA_CARD.md).

## Ask questions about a library

Select the chat icon at the top right of a library and enter a question. While the agent works, you see each step and why it was taken.
Select a finished step to see what it found: the passages of a search, or the rows and the SQL of a table query. You do not have to wait for the answer.
When it is done, the steps fold into one line above the answer. Select the line to see them again. The steps stay open when you are looking at the result of one.
The server keeps the results of the steps only for a while. After that, ask the question again to see them.
The answer names the documents it is based on. Below it you find its sources: the cited documents, each queried table with its rows and its SQL in two tabs, and the documents that were found but not cited.

- Each question is answered on its own. The agent does not know your earlier questions, so ask complete questions.
- **Expand to full page** gives long answers and wide tables more room.
- You can open **About this asset** or close the chat while the agent works. The chat goes on and is still there when you open it again.
- **New session** clears the chat. The chat is not saved: it is also gone when you leave the page.
- The stop button ends the wait for an answer. The agent may still finish its work on the server.
- Images in an answer are not shown, because loading them could tell another server what you asked.

The chat works only when an administrator has turned on the retrieval service and its agent. See [Retrieval Service Guide](RETRIEVAL_SERVICE_GUIDE.md).

## Who can change what

Viewers can read everything here but change nothing. Editors can change document sets and the libraries that they created.
A button that you may not use is disabled, and its tooltip says why. See [Roles](UI_USER_GUIDE.md#roles).
