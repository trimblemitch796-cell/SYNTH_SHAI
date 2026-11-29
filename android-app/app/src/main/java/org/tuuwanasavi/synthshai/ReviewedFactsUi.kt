package org.tuuwanasavi.synthshai

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import java.util.UUID

@Composable
internal fun ReviewedFactsDialog(
    facts: List<ReviewedFact>,
    warning: String,
    onSave: (List<ReviewedFact>) -> String?,
    onDismiss: () -> Unit
) {
    var editing by remember { mutableStateOf(false) }
    var recordId by remember { mutableStateOf("") }
    var topic by remember { mutableStateOf("") }
    var phrases by remember { mutableStateOf("") }
    var fact by remember { mutableStateOf("") }
    var source by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    fun edit(item: ReviewedFact?) {
        recordId = item?.id ?: UUID.randomUUID().toString()
        topic = item?.topic.orEmpty()
        phrases = item?.keywords?.joinToString("; ").orEmpty()
        fact = item?.fact.orEmpty()
        source = item?.source.orEmpty()
        error = ""
        editing = true
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(if (editing) "Review fact" else "Saved facts") },
        text = {
            Column(
                modifier = Modifier.heightIn(max = 420.dp).verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                if (warning.isNotBlank()) Text(warning, color = MaterialTheme.colorScheme.error)
                if (editing) {
                    Text("Save information you have checked against a source. The model uses matching facts as reference; this does not train it.")
                    OutlinedTextField(topic, { topic = it }, label = { Text("Topic (up to 60 characters)") }, modifier = Modifier.fillMaxWidth())
                    OutlinedTextField(phrases, { phrases = it }, label = { Text("Match phrases; separate with ;") }, modifier = Modifier.fillMaxWidth())
                    OutlinedTextField(fact, { fact = it }, label = { Text("Reviewed fact (up to 400 characters)") }, modifier = Modifier.fillMaxWidth(), maxLines = 6)
                    OutlinedTextField(source, { source = it }, label = { Text("Source (up to 240 characters)") }, modifier = Modifier.fillMaxWidth(), maxLines = 3)
                    Text("Use 1–6 match phrases, each 3–40 characters. Matching uses words in your current question.", style = MaterialTheme.typography.bodySmall)
                } else {
                    Text("These facts stay after Clear chat and app restarts. Review sources and edit or remove facts here. Up to two matching facts are supplied with each question.")
                    if (facts.isEmpty()) Text("No saved facts.")
                    facts.forEach { item ->
                        Text(item.topic, style = MaterialTheme.typography.titleSmall)
                        SelectionContainer { Text(item.fact) }
                        SelectionContainer { Text(item.source, style = MaterialTheme.typography.bodySmall) }
                        Text("Matches: ${item.keywords.joinToString("; ")}", style = MaterialTheme.typography.bodySmall)
                        Row {
                            TextButton(onClick = { edit(item) }) { Text("Edit") }
                            TextButton(onClick = { error = onSave(facts.filterNot { it.id == item.id }).orEmpty() }) { Text("Remove") }
                        }
                    }
                }
                if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
            }
        },
        confirmButton = {
            if (editing) TextButton(onClick = {
                try {
                    val item = ReviewedFact(recordId, topic.trim(), phrases.split(';').map { it.trim() }.filter { it.isNotBlank() }, fact.trim(), source.trim())
                    ReviewedFacts.validate(item)
                    val updated = if (facts.any { it.id == recordId }) facts.map { if (it.id == recordId) item else it } else facts + item
                    error = onSave(updated).orEmpty()
                    if (error.isEmpty()) editing = false
                } catch (e: IllegalArgumentException) { error = e.message ?: "Check the fact fields." }
            }) { Text("Save reviewed fact") }
            else TextButton(enabled = facts.size < ReviewedFacts.maxRecords, onClick = { edit(null) }) { Text("Add fact") }
        },
        dismissButton = {
            TextButton(onClick = { if (editing) { editing = false; error = "" } else onDismiss() }) {
                Text(if (editing) "Back" else "Close")
            }
        }
    )
}

@Composable
internal fun ModelInputDialog(
    text: String,
    sent: Boolean,
    facts: List<ReviewedFact>,
    historyLines: Int?,
    onDismiss: () -> Unit
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Model input") },
        text = {
            Column(
                modifier = Modifier.heightIn(max = 440.dp).verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                Text(if (sent) "Submitted to the native engine for the latest request." else "Prepared for the latest request; not submitted to the native engine.")
                Text("This view is held only in this screen session. It is cleared with Clear chat and is not written to logs.", style = MaterialTheme.typography.bodySmall)
                if (historyLines != null) Text("Previous messages included: $historyLines")
                Text("Reviewed facts included: ${facts.size}")
                facts.forEach { item ->
                    SelectionContainer { Text("${item.topic}\n${item.fact}\n${item.source}", style = MaterialTheme.typography.bodySmall) }
                }
                Text("Exact prompt", style = MaterialTheme.typography.titleSmall)
                SelectionContainer { Text(text, style = MaterialTheme.typography.bodySmall) }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("Close") } }
    )
}
